import asyncio
import hashlib
import json

import pytest
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.genai import types

from factory_app import config, evidence, llm, state
from factory_app.agents import build_agent
from factory_app.orchestrator import Orchestrator
from factory_app.prompts import load_contract
from factory_app.tools import MAX_REPORT_PAGE_CHARS, LocalToolContext, read_repo_file


def test_evidence_packs_actual_request_and_preserves_inventory(tmp_path, monkeypatch):
    run = tmp_path / "CR-002"
    run.mkdir()
    checkpoint = state.new_state("CR-002", "main", max_fix_rounds=2)
    checkpoint["status"] = state.Status.CONSOLIDATING_EVIDENCE.value
    checkpoint["evidence"] = {"missing": ["pip-audit.json"]}
    files = {
        "07-verification.txt": "RESULT: PASS",
        "07-verification.r1.txt": "historic traceback\n" * 9_000,
        "07-verification.r2.txt": "short archived verification",
        "12-re-verification.r12.txt": "old re-verification\n" * 9_000,
        "04-human-plan-approval.md": "Human decision: APPROVED",
        "10-human-review-decisions.md": "Human decision: ACCEPTED",
        "findings.json": '{"findings": []}',
        "traceability.md": "AC-CR002.3 -> TASK-03",
        "01-intake-report.md": ('\\"\n' * 11_000) + "intake end",
        "05-coder-report.md": "implementation\n" * 2_500,
        "06-test-analysis.md": "test evidence\n" * 2_500,
        "factory-state.json": json.dumps(checkpoint),
    }
    for name, content in files.items():
        (run / name).write_text(content, encoding="utf-8")
    summary = evidence.build_run_summary(run, checkpoint, [])
    (run / "factory-run.json").write_text(json.dumps(summary), encoding="utf-8")
    before = {path.name: path.read_bytes() for path in run.iterdir()}

    orch = Orchestrator("CR-002", runs_dir=tmp_path)
    contract = load_contract("evidence")
    provided, on_demand, message = orch._evidence_input(contract, "Evidence request\n\n")
    prefix = "runs/CR-002/"
    assert provided[:5] == [prefix + name for name in (
        "07-verification.txt", "04-human-plan-approval.md", "10-human-review-decisions.md",
        "findings.json", "traceability.md",
    )]
    assert message.index("#evidence.missing") < message.index("RESULT: PASS")
    assert '["pip-audit.json"]' in message
    assert "historic traceback" not in message and "old re-verification" not in message
    assert prefix + "07-verification.r1.txt" in on_demand
    assert prefix + "07-verification.r2.txt" in on_demand
    assert prefix + "12-re-verification.r12.txt" in on_demand
    assert prefix + "01-intake-report.md" in on_demand  # fits as raw text, but not as JSON
    assert prefix + "06-test-analysis.md" in on_demand   # fits alone, but not cumulatively
    assert set(provided + on_demand) == {prefix + name for name in before}

    ctx = LocalToolContext("EvidenceAgent", {
        "runs_dir": str(tmp_path),
        "run_files": [entry.replace("<CR>", "CR-002") for entry in contract["context"]],
    })
    for rel in on_demand:
        name = rel.removeprefix(prefix)
        page = read_repo_file(rel, tool_context=ctx)
        page_size = MAX_REPORT_PAGE_CHARS
        expected_offset = page_size if len(files[name]) > page_size else None
        assert page["ok"] and page["next_offset"] == expected_offset
        assert summary["artifacts"][name] == hashlib.sha256(before[name]).hexdigest()
    assert {path.name: path.read_bytes() for path in run.iterdir()} == before

    class CapturedRequest(Exception):
        pass

    def refuse_provider(*args, **kwargs):
        pytest.fail("a test request reached the Gemini provider")

    monkeypatch.setattr(Gemini, "generate_content_async", refuse_provider)
    agent = build_agent("evidence")
    budget_guard = agent.before_model_callback

    async def capture(callback_context, llm_request):
        assert llm_request.config.system_instruction and llm_request.config.tools
        assert 35_000 < llm.serialized_input_chars(llm_request) <= 60_000
        await budget_guard(callback_context, llm_request)
        raise CapturedRequest

    agent.before_model_callback = capture
    with pytest.raises(CapturedRequest):
        asyncio.run(llm._run_once(agent, message, {}))


@pytest.mark.parametrize("name", ["07-verification.r1.txt", "12-re-verification.r12.txt"])
def test_historical_verification_pages_reconstruct_original(tmp_path, name):
    run = tmp_path / "CR-002"
    run.mkdir()
    original = "regresión: descripción\n" * 450
    path = run / name
    path.write_text(original, encoding="utf-8")
    before = path.read_bytes()
    rel = f"runs/CR-002/{name}"
    # Archived reports use the report page size for every role allowed to read them.
    ctx = LocalToolContext("CoderAgent", {"runs_dir": str(tmp_path), "run_files": [rel]})
    first = read_repo_file(rel, tool_context=ctx)
    second = read_repo_file(rel, offset=first["next_offset"], tool_context=ctx)
    final = read_repo_file(rel, offset=second["next_offset"], tool_context=ctx)
    assert first["next_offset"] == 4_000 and second["next_offset"] == 8_000
    assert final["next_offset"] is None
    assert first["content"] == original[:4_000] + "\n...[TRUNCATED]..."
    assert second["content"] == original[4_000:8_000] + "\n...[TRUNCATED]..."
    assert final["content"] == original[8_000:]
    assert path.read_bytes() == before
    assert not read_repo_file(rel.replace("CR-002", "CR-003"), tool_context=ctx)["ok"]


def test_evidence_initial_cap_and_later_global_cap(monkeypatch):
    monkeypatch.setattr(config, "MODEL_MAX_INPUT_CHARS", 80_000)
    callback = build_agent("evidence").before_model_callback
    initial = LlmRequest(contents=[llm.user_content("a" * 59_000)],
                         config=types.GenerateContentConfig(system_instruction="a" * 2_000))
    with pytest.raises(llm.AgentPaused, match="Initial Evidence input.*exceeding 60000"):
        asyncio.run(callback(None, initial))
    initial.contents.append(types.Content(role="model", parts=[types.Part(text="thinking")]))
    asyncio.run(callback(None, initial))
    initial.contents.append(llm.user_content("a" * 20_000))
    with pytest.raises(llm.AgentPaused, match="FACTORY_MODEL_MAX_INPUT_CHARS=80000"):
        asyncio.run(callback(None, initial))
