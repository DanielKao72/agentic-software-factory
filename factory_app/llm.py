"""The ONE path through which every Gemini call flows.

- `call_with_retry` retries 429 RESOURCE_EXHAUSTED with exponential backoff
  (+ jitter, honouring the server's retryDelay hint) and reports each retry
  through `on_retry` so the orchestrator can log it into the run.
- `run_agent` executes one ADK agent in a brand-new in-memory session whose
  state contains only what the orchestrator passes in. No conversation is
  shared between agents. After OVERLOAD_SWITCH_AFTER consecutive 503s it moves
  the agent to the next model of `config.fallback_models`, and logs the switch.
- `pace_model_call` (an ADK before_model_callback) spaces requests to the same
  model by MIN_REQUEST_INTERVAL_S, so a multi-step agent does not burst past
  the free tier's per-minute quota.

When retries are exhausted, `RateLimitExhausted` is raised. The orchestrator
has already checkpointed the last completed step, so `factory resume CR-XXX`
continues from there instead of starting over.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from . import config

T = TypeVar("T")


class RateLimitExhausted(RuntimeError):
    """Raised after RETRY_MAX_ATTEMPTS consecutive 429s; the run is resumable.

    `daily` marks a per-day quota; `model` is the model Google names in the error
    (it may differ from the one requested when two models share a quota)."""

    def __init__(self, message: str, *, daily: bool = False, model: str | None = None,
                 quota: str = ""):
        super().__init__(message)
        self.daily, self.model, self.quota = daily, model, quota


def _unwrap(exc: BaseException) -> BaseException:
    """ADK wraps model errors (e.g. DynamicNodeFailError); find the genai error."""
    seen = exc
    while seen is not None:
        if getattr(seen, "code", None) in (429, 503):
            return seen
        seen = seen.__cause__ or seen.__context__
    return exc


def is_rate_limited(exc: BaseException) -> bool:
    exc = _unwrap(exc)
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "")
    return code == 429 or "RESOURCE_EXHAUSTED" in status or "RESOURCE_EXHAUSTED" in str(exc)


def is_overloaded(exc: BaseException) -> bool:
    """503 UNAVAILABLE ('model is experiencing high demand') is also transient."""
    exc = _unwrap(exc)
    return getattr(exc, "code", None) == 503 or "UNAVAILABLE" in str(getattr(exc, "status", ""))


def retry_delay_hint(exc: BaseException) -> float | None:
    """Extract google.rpc.RetryInfo.retryDelay (e.g. '27s') if the server sent one."""
    details = getattr(_unwrap(exc), "details", None)
    text = repr(details) if details is not None else str(exc)
    match = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", text)
    return float(match.group(1)) if match else None


def quota_id(exc: BaseException) -> str:
    """google.rpc.QuotaFailure quotaId, e.g. 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'."""
    details = getattr(_unwrap(exc), "details", None)
    match = re.search(r"quotaId['\"]?\s*[:=]\s*['\"]([\w-]+)", repr(details) if details else "")
    return match.group(1) if match else ""


def backoff_delay(attempt: int, hint: float | None, rng: Callable[[], float]) -> float:
    exp = config.RETRY_BASE_DELAY_S * (2 ** (attempt - 1))
    delay = max(exp, hint or 0.0) + rng() * config.RETRY_BASE_DELAY_S
    return min(delay, config.RETRY_MAX_DELAY_S)


def call_with_retry(
    fn: Callable[[], T],
    *,
    on_retry: Callable[[dict], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
    max_attempts: int | None = None,
) -> T:
    attempts = max_attempts or config.RETRY_MAX_ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - re-raised unless transient
            kind = "429" if is_rate_limited(exc) else "503" if is_overloaded(exc) else None
            if kind is None:
                raise
            quota = quota_id(exc) if kind == "429" else ""
            if "PerDay" in quota:  # waiting minutes cannot fix a daily quota: pause now
                details = repr(getattr(_unwrap(exc), "details", ""))
                match = re.search(r"'model': '([\w.-]+)'", details)
                model = match.group(1) if match else None
                raise RateLimitExhausted(
                    f"daily quota exhausted for {model or 'model'} ({quota})",
                    daily=True, model=model, quota=quota,
                ) from exc
            if attempt == attempts:
                raise RateLimitExhausted(f"{kind} persisted after {attempts} attempts") from exc
            delay = backoff_delay(attempt, retry_delay_hint(exc), rng)
            if on_retry:
                on_retry({"attempt": attempt, "delay_s": round(delay, 2), "error": kind,
                          **({"quota": quota} if quota else {})})
            sleep(delay)
    raise AssertionError("unreachable")


class ModelPacer:
    """Keeps at least `interval` seconds between two requests to the same model."""

    def __init__(
        self,
        interval: Callable[[], float] = lambda: config.MIN_REQUEST_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ):
        self._interval, self._clock, self._sleep = interval, clock, sleep
        self._last: dict[str, float] = {}

    async def wait(self, model: str) -> float:
        """Sleep until `model` may be called again; return the time waited."""
        last = self._last.get(model)
        delay = 0.0 if last is None else max(0.0, self._interval() - (self._clock() - last))
        if delay:
            await self._sleep(delay)
        self._last[model] = self._clock()
        return delay


_PACER = ModelPacer()


async def pace_model_call(callback_context: Any, llm_request: Any) -> None:
    """ADK before_model_callback: wait for the model's slot; never alters the request."""
    await _PACER.wait(str(getattr(llm_request, "model", None) or "default"))
    return None


# Models whose daily quota ran out in this process. A later `factory resume` starts
# clean, which is right once the quota has reset.
_EXHAUSTED: set[str] = set()


class _ModelFallback:
    """Moves an agent along its fallback chain: after N consecutive 503s on one model,
    or at once when a model's daily quota is exhausted. Exhausted models are skipped."""

    def __init__(self, agent: Any, on_retry: Callable[[dict], None] | None):
        self.agent, self.on_retry = agent, on_retry
        self.chain = [agent.model, *config.fallback_models(agent.model)]
        self.overloads = 0

    def _next_available(self) -> str | None:
        current = self.chain.index(self.agent.model) if self.agent.model in self.chain else -1
        return next((m for m in self.chain[current + 1:] if m not in _EXHAUSTED), None)

    def _switch(self, info: dict) -> bool:
        nxt = self._next_available()
        if nxt is None:
            return False
        self.agent.model, self.overloads = nxt, 0
        info["switched_to"] = nxt
        return True

    def _emit(self, info: dict) -> None:
        if self.on_retry:
            self.on_retry(info)

    def __call__(self, info: dict) -> None:
        """on_retry hook for call_with_retry (transient 429/503)."""
        info = {**info, "model": self.agent.model}
        self.overloads = self.overloads + 1 if info["error"] == "503" else 0
        if self.overloads >= config.OVERLOAD_SWITCH_AFTER:
            self._switch(info)
        self._emit(info)

    def skip_exhausted(self) -> None:
        """Before the first call: never spend a request on a model known to be exhausted."""
        if self.agent.model in _EXHAUSTED:
            info = {"error": "429", "quota": "daily (already exhausted)",
                    "model": self.agent.model}
            if self._switch(info):
                self._emit(info)

    def switch_after_daily(self, exc: RateLimitExhausted) -> bool:
        """Daily quota gone: mark the requested and the reported model, try the next one."""
        info = {"error": "429", "quota": exc.quota, "model": self.agent.model}
        _EXHAUSTED.update(m for m in (self.agent.model, exc.model) if m)
        switched = self._switch(info)
        if switched:
            self._emit(info)
        return switched


@dataclass
class AgentResult:
    text: str
    state: dict[str, Any] = field(default_factory=dict)
    llm_calls: int = 0


def run_agent(
    agent: Any,
    message: str,
    *,
    initial_state: dict[str, Any] | None = None,
    on_retry: Callable[[dict], None] | None = None,
) -> AgentResult:
    """Run one ADK agent in a fresh session (retrying the whole call on 429/503,
    switching to a fallback model when the current one stays overloaded or its daily
    quota runs out). Raises RateLimitExhausted only when no model is left."""
    config.ensure_api_key()
    fallback = _ModelFallback(agent, on_retry)
    fallback.skip_exhausted()
    while True:
        try:
            return call_with_retry(
                lambda: _loop().run_until_complete(
                    _run_once(agent, message, dict(initial_state or {}))),
                on_retry=fallback,
            )
        except RateLimitExhausted as exc:
            if not (exc.daily and fallback.switch_after_daily(exc)):
                raise


_LOOP: asyncio.AbstractEventLoop | None = None


def _loop() -> asyncio.AbstractEventLoop:
    """One event loop per process: the genai HTTP client outlives a single call, and
    closing it on a dead loop (asyncio.run per call) floods stderr on Windows."""
    global _LOOP
    if _LOOP is None or _LOOP.is_closed():
        _LOOP = asyncio.new_event_loop()
    return _LOOP


async def _run_once(agent: Any, message: str, initial_state: dict[str, Any]) -> AgentResult:
    from google.adk.agents.run_config import RunConfig
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    service = InMemorySessionService()
    session = await service.create_session(
        app_name="factory", user_id="factory", state=initial_state, session_id=uuid.uuid4().hex
    )
    runner = Runner(app_name="factory", agent=agent, session_service=service)
    content = types.Content(role="user", parts=[types.Part(text=message)])
    final_text, llm_calls = "", 0
    async for event in runner.run_async(
        user_id="factory",
        session_id=session.id,
        new_message=content,
        run_config=RunConfig(max_llm_calls=config.MAX_AGENT_STEPS),
    ):
        if event.content is not None and event.content.role == "model":
            llm_calls += 1  # one model turn (tool-response events have role "user")
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts)
    done = await service.get_session(app_name="factory", user_id="factory", session_id=session.id)
    return AgentResult(text=final_text, state=dict(done.state) if done else {}, llm_calls=llm_calls)
