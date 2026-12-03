"""Single place for models, limits and environment handling.

Change a model here (or via env var) and every agent, the eval judge and the
wrapper pick it up. The factory only supports the Gemini Developer API
(Google AI Studio key); Vertex / enterprise settings are refused.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env", override=False)

# --- Models -----------------------------------------------------------------
# Verified with models.list on 2026-11-17. The Gemini free tier caps each model at a
# small number of requests per day (gemini-3.8-flash: 20/day), and one full CR run
# needs ~25-40. Each model has its OWN daily quota on the same key, so roles are
# split across Flash models (decision by the project owner, 2026-11-17):
#   independent judgment (Reviewer, Security, eval judge) -> newest Flash
#   requirements/planning                                 -> previous Flash
#   implementation/test analysis                          -> older Flash
#   evidence consolidation                                -> Flash-Lite
# The contracts name these symbols; the IDs live only here.
FLASH_MODEL = os.getenv("FACTORY_MODEL", "gemini-3.6-flash")
PLANNING_MODEL = os.getenv("FACTORY_PLANNING_MODEL", "gemini-3.7-flash")
CODING_MODEL = os.getenv("FACTORY_CODING_MODEL", "gemini-3.5-flash")
LITE_MODEL = os.getenv("FACTORY_LITE_MODEL", "gemini-3.5-flash-lite")
JUDGE_MODEL = FLASH_MODEL  # keep in sync with tests/eval/eval_config.yaml

AGENT_MODELS: dict[str, str] = {
    "intake": PLANNING_MODEL,
    "planner": PLANNING_MODEL,
    "coder": CODING_MODEL,
    "test_analyst": CODING_MODEL,
    "reviewer": FLASH_MODEL,
    "security": FLASH_MODEL,
    "evidence": LITE_MODEL,  # consolidation only
}

# --- Rate-limit wrapper (factory_app/llm.py) --------------------------------
RETRY_MAX_ATTEMPTS = int(os.getenv("FACTORY_RETRY_MAX_ATTEMPTS", "8"))
RETRY_BASE_DELAY_S = float(os.getenv("FACTORY_RETRY_BASE_DELAY_S", "2"))
RETRY_MAX_DELAY_S = float(os.getenv("FACTORY_RETRY_MAX_DELAY_S", "90"))
# Minimum gap between two requests to the SAME model (one agent run makes up to
# MAX_AGENT_STEPS model calls back to back; 12s keeps each model at ~5 requests/minute).
MIN_REQUEST_INTERVAL_S = float(os.getenv("FACTORY_MIN_REQUEST_INTERVAL_S", "12"))
# After this many consecutive 503s on one model, the agent moves to the next fallback model.
OVERLOAD_SWITCH_AFTER = int(os.getenv("FACTORY_OVERLOAD_SWITCH_AFTER", "2"))


def fallback_models(model: str) -> list[str]:
    """Models to try, in order, when `model` is overloaded (503).

    FACTORY_FALLBACK_MODELS (comma-separated) overrides the default, which reuses only the
    model IDs already configured above: no new, unverified IDs.
    """
    raw = os.getenv("FACTORY_FALLBACK_MODELS", "")
    chain = [m.strip() for m in raw.split(",") if m.strip()] or [
        FLASH_MODEL, CODING_MODEL, PLANNING_MODEL, LITE_MODEL]
    return [m for m in dict.fromkeys(chain) if m != model]

# --- Loop limits --------------------------------------------------------------
MAX_FIX_ROUNDS = 2  # Gate 2 fix -> reverify -> re-review rounds, then NOT_READY
MAX_VERIFY_ATTEMPTS = 3  # VERIFY_FAILED -> Coder retries before escalating
MAX_AGENT_STEPS = max(1, int(os.getenv("FACTORY_MAX_AGENT_STEPS", "15")))
VERIFICATION_CONTEXT_CHARS = max(512, int(os.getenv("FACTORY_VERIFICATION_CONTEXT_CHARS", "8000")))
EVIDENCE_MAX_INITIAL_INPUT_CHARS = 60_000
MODEL_MAX_INPUT_CHARS = max(0, int(os.getenv("FACTORY_MODEL_MAX_INPUT_CHARS", "80000")))
INPUT_TOKEN_RETRIES = max(0, int(os.getenv("FACTORY_INPUT_TOKEN_RETRIES", "1")))

# --- Git ----------------------------------------------------------------------
BASE_BRANCH = os.getenv("FACTORY_BASE_BRANCH", "main")
BRANCH_PREFIX = "factory/"

_FORBIDDEN_ENV = ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE")


def ensure_api_key() -> None:
    """Accept GOOGLE_API_KEY (starter) or GEMINI_API_KEY; refuse Vertex/enterprise.

    Never returns or logs the key itself.
    """
    for var in _FORBIDDEN_ENV:
        if os.getenv(var, "").strip().lower() in {"1", "true", "yes"}:
            raise RuntimeError(f"{var} is enabled; the factory only uses the Gemini Developer API")
    if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY in .env (Google AI Studio key)")
