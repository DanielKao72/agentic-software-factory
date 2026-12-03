"""The 429 wrapper is deterministic: no network, no sleeping."""

import pytest
from google.genai.errors import ClientError

from factory_app import config
from factory_app.llm import (
    RateLimitExhausted,
    call_with_retry,
    is_rate_limited,
    retry_delay_hint,
)


def _quota_error(retry_delay: str | None = None) -> ClientError:
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}]
    body = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "quota",
            "details": details if retry_delay else [],
        }
    }
    return ClientError(429, body)


def test_429_is_retried_then_succeeds_and_retries_are_logged():
    calls, retries, sleeps = [], [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise _quota_error()
        return "ok"

    result = call_with_retry(flaky, on_retry=retries.append, sleep=sleeps.append, rng=lambda: 0)
    assert result == "ok"
    assert len(calls) == 3
    assert [r["attempt"] for r in retries] == [1, 2]
    assert sleeps == [config.RETRY_BASE_DELAY_S, config.RETRY_BASE_DELAY_S * 2]  # exponential


def test_server_retry_delay_hint_is_honoured():
    err = _quota_error("27s")
    assert is_rate_limited(err)
    assert retry_delay_hint(err) == 27.0
    sleeps = []
    attempts = iter([err])

    def once():
        for e in attempts:
            raise e
        return "ok"

    call_with_retry(once, sleep=sleeps.append, rng=lambda: 0)
    assert sleeps == [27.0]


def test_persistent_429_raises_resumable_error():
    def always():
        raise _quota_error()

    with pytest.raises(RateLimitExhausted):
        call_with_retry(always, sleep=lambda _: None, rng=lambda: 0, max_attempts=3)


def test_503_overload_wrapped_by_adk_is_retried_and_labelled():
    from google.genai.errors import ServerError

    class AdkWrapper(Exception):
        pass

    calls, retries = [], []

    def overloaded_once():
        calls.append(1)
        if len(calls) == 1:
            try:
                raise ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE"}})
            except ServerError as inner:
                raise AdkWrapper("Dynamic node failed") from inner
        return "ok"

    assert call_with_retry(overloaded_once, on_retry=retries.append, sleep=lambda _: None) == "ok"
    assert retries[0]["error"] == "503"


def test_daily_quota_pauses_immediately_instead_of_retrying():
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
    calls = []

    def daily():
        calls.append(1)
        raise ClientError(429, body)

    with pytest.raises(RateLimitExhausted, match="daily quota"):
        call_with_retry(daily, sleep=lambda _: None)
    assert len(calls) == 1


def test_per_minute_quota_is_retried_and_quota_id_logged():
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}}
    calls, retries = [], []

    def per_minute_once():
        calls.append(1)
        if len(calls) == 1:
            raise ClientError(429, body)
        return "ok"

    call_with_retry(per_minute_once, on_retry=retries.append, sleep=lambda _: None)
    assert retries[0]["quota"].startswith("GenerateRequestsPerMinute")


def test_non_429_errors_are_not_retried():
    calls = []

    def boom():
        calls.append(1)
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        call_with_retry(boom, sleep=lambda _: None)
    assert len(calls) == 1


def test_pacer_spaces_requests_to_the_same_model_only():
    import asyncio

    from factory_app.llm import ModelPacer

    now, slept = [100.0], []

    async def fake_sleep(delay):
        slept.append(delay)
        now[0] += delay

    pacer = ModelPacer(interval=lambda: 12.0, clock=lambda: now[0], sleep=fake_sleep)
    run = asyncio.new_event_loop().run_until_complete
    assert run(pacer.wait("model-a")) == 0.0  # first call never waits
    now[0] += 5
    assert run(pacer.wait("model-a")) == 7.0  # 12 - 5 elapsed
    assert run(pacer.wait("model-b")) == 0.0  # other models have their own slot
    now[0] += 30
    assert run(pacer.wait("model-a")) == 0.0  # interval already passed
    assert slept == [7.0]


def test_fallback_models_override_excludes_current_and_dedupes(monkeypatch):
    monkeypatch.setenv("FACTORY_FALLBACK_MODELS", "m-a, m-b,m-a,m-c")
    assert config.fallback_models("m-b") == ["m-a", "m-c"]
    monkeypatch.delenv("FACTORY_FALLBACK_MODELS")
    assert config.FLASH_MODEL not in config.fallback_models(config.FLASH_MODEL)


DAILY = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"


@pytest.fixture(autouse=True)
def _fresh_exhausted_models():
    from factory_app import llm

    llm._EXHAUSTED.clear()
    yield
    llm._EXHAUSTED.clear()


def _daily_error(reported_model: str) -> ClientError:
    """429 per-day quota; Google names the model whose quota ran out."""
    return ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": DAILY, "quotaDimensions": {"model": reported_model}}]}]}})


def _run_agent_with(monkeypatch, errors, *, start="model-a", chain="model-a,model-b"):
    """run_agent with a fake ADK call that raises `errors` in order, then succeeds.

    An error is 503, 429 (per minute) or ("daily", <model Google names>)."""
    from google.genai.errors import ServerError

    from factory_app import llm

    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-a-real-key")
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    monkeypatch.setenv("FACTORY_FALLBACK_MODELS", chain)
    used, pending = [], list(errors)

    async def fake_run_once(agent, message, state):
        used.append(agent.model)
        if pending:
            err = pending.pop(0)
            if err == 503:
                raise ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE"}})
            if isinstance(err, tuple):
                raise _daily_error(err[1])
            raise _quota_error()
        return llm.AgentResult(text="ok")

    monkeypatch.setattr(llm, "_run_once", fake_run_once)
    monkeypatch.setattr(llm, "call_with_retry", _no_sleep(call_with_retry))  # the original

    class Agent:
        model = start

    agent, retries = Agent(), []
    try:
        llm.run_agent(agent, "go", on_retry=retries.append)
    finally:
        _run_agent_with.last = (agent, used, retries)
    return agent, used, retries


def _no_sleep(fn):
    return lambda f, **kw: fn(f, sleep=lambda _: None, rng=lambda: 0, **kw)


def test_persistent_503_switches_to_fallback_model_and_logs_it(monkeypatch):
    agent, used, retries = _run_agent_with(monkeypatch, [503, 503])
    assert used == ["model-a", "model-a", "model-b"]
    assert agent.model == "model-b"
    assert [r.get("switched_to") for r in retries] == [None, "model-b"]
    assert all(r["model"] == "model-a" for r in retries)


def test_per_minute_429_keeps_the_same_model(monkeypatch):
    agent, used, retries = _run_agent_with(monkeypatch, [429, 429, 429])
    assert set(used) == {"model-a"}
    assert not any("switched_to" in r for r in retries)


def test_daily_quota_switches_to_fallback_instead_of_pausing(monkeypatch):
    agent, used, retries = _run_agent_with(monkeypatch, [("daily", "model-a")])
    assert used == ["model-a", "model-b"]
    assert agent.model == "model-b"
    assert retries == [{"error": "429", "quota": DAILY, "model": "model-a",
                        "switched_to": "model-b"}]


def test_daily_quota_on_every_model_still_pauses(monkeypatch):
    with pytest.raises(RateLimitExhausted, match="daily quota") as exc:
        _run_agent_with(monkeypatch, [("daily", "model-a"), ("daily", "model-b")])
    assert exc.value.daily
    _, used, _ = _run_agent_with.last
    assert used == ["model-a", "model-b"]


def test_shared_quota_marks_the_reported_model_and_later_agents_skip_it(monkeypatch):
    # model-a's requests count against model-x's quota (like gemini-3.7 -> 3.8).
    chain = "model-a,model-x,model-b"
    agent, used, _ = _run_agent_with(monkeypatch, [("daily", "model-x")], chain=chain)
    assert used == ["model-a", "model-b"]  # model-x is skipped: its quota is gone too
    agent, used, retries = _run_agent_with(monkeypatch, [], start="model-x", chain=chain)
    assert used == ["model-b"]  # no request is spent on model-x
    assert retries[0]["switched_to"] == "model-b"


def test_overload_switch_skips_exhausted_models(monkeypatch):
    from factory_app import llm

    llm._EXHAUSTED.add("model-b")
    agent, used, _ = _run_agent_with(monkeypatch, [503, 503], chain="model-a,model-b,model-c")
    assert used == ["model-a", "model-a", "model-c"]


def test_vertex_mode_is_refused(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    with pytest.raises(RuntimeError, match="Developer API"):
        config.ensure_api_key()


def test_gemini_api_key_is_accepted(monkeypatch):
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    config.ensure_api_key()
    import os

    assert os.environ["GOOGLE_API_KEY"] == "test-not-a-real-key"  # pragma: allowlist secret


def _input_quota_error():
    return ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"violations": [{"quotaId": "GenerateContentInputTokensPerModelPerMinute-FreeTier"}]}]}})


def test_input_token_429_has_its_own_retry_budget(monkeypatch):
    monkeypatch.setattr(config, "INPUT_TOKEN_RETRIES", 1)
    calls, retries = [], []

    def saturated():
        calls.append(1)
        raise _input_quota_error()

    with pytest.raises(RateLimitExhausted, match="input-token quota") as exc:
        call_with_retry(saturated, on_retry=retries.append, sleep=lambda _: None)
    assert len(calls) == 2 and exc.value.kind == "input_tokens"
    assert [entry["quota_kind"] for entry in retries] == ["input_tokens"]


def test_input_quota_fallback_is_finite_and_uses_only_configured_models(monkeypatch):
    from factory_app import llm

    monkeypatch.setattr(config, "ensure_api_key", lambda: None)
    monkeypatch.setattr(config, "INPUT_TOKEN_RETRIES", 0)
    monkeypatch.setenv("FACTORY_FALLBACK_MODELS", "model-b,model-b")
    used, retries = [], []

    async def unavailable(agent, message, state):
        used.append(agent.model)
        raise _input_quota_error()

    monkeypatch.setattr(llm, "_run_once", unavailable)

    class Agent:
        model = "model-a"

    with pytest.raises(RateLimitExhausted, match="input-token quota"):
        llm.run_agent(Agent(), "diagnostics", on_retry=retries.append)
    assert used == ["model-a", "model-b"]
    assert [event.get("switched_to") for event in retries] == ["model-b", None]
    assert not llm._EXHAUSTED  # minute quota does not blacklist a model for the process


def test_over_budget_adk_request_pauses_before_pacing(monkeypatch):
    import asyncio

    from google.adk.models.llm_request import LlmRequest
    from google.genai import types

    from factory_app import llm

    monkeypatch.setattr(config, "MODEL_MAX_INPUT_CHARS", 200)
    request = LlmRequest(model="model-a", contents=[
        types.Content(role="user", parts=[types.Part(text="a" * 201)]),
    ])

    async def should_not_send(model):
        raise AssertionError("input check should run before pacing")

    monkeypatch.setattr(llm._PACER, "wait", should_not_send)
    with pytest.raises(llm.AgentPaused, match="No request was sent"):
        asyncio.run(llm.pace_model_call(None, request))


def test_wrapped_adk_call_limit_pauses_without_replay():
    from google.adk.agents.invocation_context import LlmCallsLimitExceededError

    from factory_app.llm import AgentPaused

    calls = []

    def limited():
        calls.append(1)
        raise ExceptionGroup("ADK", [LlmCallsLimitExceededError("limit")])

    with pytest.raises(AgentPaused, match="FACTORY_MAX_AGENT_STEPS"):
        call_with_retry(limited, sleep=lambda _: None)
    assert len(calls) == 1


def test_models_already_at_daily_quota_are_not_called_again(monkeypatch):
    from factory_app import llm

    llm._EXHAUSTED.update(("model-a", "model-b"))
    with pytest.raises(RateLimitExhausted, match="daily quota"):
        _run_agent_with(monkeypatch, [])
    assert _run_agent_with.last[1] == []


def test_cli_reports_controlled_pause_with_resume_command(monkeypatch, capsys, runs_dir):
    from factory_app.llm import AgentPaused
    from scripts import factory

    def pause(orch):
        raise AgentPaused("ADK invocation limit reached")

    monkeypatch.setattr(factory.Orchestrator, "resume", pause)
    assert factory.main(["resume", "CR-002"]) == 75
    assert "ADK invocation limit reached" in capsys.readouterr().err
