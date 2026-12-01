import json

import pytest

from factory_app.state import Status, new_state, save
from factory_app.tools import write_run_evidence
from tests.factory.scripted_replies import EVIDENCE_READY, reply


def _write_summary(ctx):
    result = write_run_evidence(
        "14-evidence-summary.md",
        "# Evidence summary\n\nRecommendation: READY\n",
        tool_context=ctx,
    )
    assert result["ok"]
    return EVIDENCE_READY


def _evidence_orch(make_orch, runs_dir, response):
    run_dir = runs_dir / "CR-001"
    run_dir.mkdir(exist_ok=True)
    initial_state = new_state("CR-001", "main", 2)
    initial_state["status"] = Status.CONSOLIDATING_EVIDENCE.value
    save(run_dir, initial_state)
    for name in (
        "00-change-request.md",
        "01-intake-report.md",
        "03-implementation-plan.md",
        "04-human-plan-approval.md",
        "06-test-analysis.md",
        "07-verification.txt",
        "08-review-report.md",
        "09-security-report.md",
        "11-human-finding-decisions.md",
    ):
        (run_dir / name).write_text(f"Evidence: {name}\n", encoding="utf-8")
    (run_dir / "10-findings.json").write_text(
        json.dumps({"findings": [{"id": "RF-01", "decision": "REJECTED"}]}),
        encoding="utf-8",
    )
    for name in ("semgrep.json", "pip-audit.json", "secrets.json"):
        (run_dir / name).write_text('{"status":"OK"}', encoding="utf-8")
    (run_dir / "context-log.jsonl").write_text('{"agent":"reviewer"}\n', encoding="utf-8")
    (run_dir / "07-junit.xml").write_text("<testsuite tests='1' failures='0'/>",
                                           encoding="utf-8")
    initial_state["human_gates"]["review"] = "DECIDED"
    save(run_dir, initial_state)
    return make_orch("CR-001", evidence=[response])


def test_evidence_agent_writes_summary_and_stops_before_release(make_orch, runs_dir):
    run_dir = runs_dir / "CR-001"
    run_dir.mkdir()
    (run_dir / "14-evidence-summary.md").write_text("Previous report", encoding="utf-8")
    orch = _evidence_orch(make_orch, runs_dir, _write_summary)

    st = orch.advance()

    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert st["human_gates"]["release"] == "PENDING"
    assert st["evidence"] == {
        "status": "COMPLETE",
        "recommendation": "READY",
        "missing_evidence": [],
        "open_risks": [],
    }
    summary = run_dir / "14-evidence-summary.md"
    assert "Recommendation: READY" in summary.read_text(encoding="utf-8")
    assert (run_dir / "14-evidence-summary.r1.md").read_text(encoding="utf-8") == \
        "Previous report"
    call = orch.runner.calls[0]
    assert call["agent"] == "evidence"
    for artifact in ("07-verification.txt", "10-findings.json", "semgrep.json",
                     "context-log.jsonl", "07-junit.xml"):
        assert f'runs/CR-001/{artifact}' in call["message"]
    assert "14-evidence-summary.md" not in call["message"]


def test_not_ready_recommendation_is_recorded_for_human_gate(make_orch, runs_dir):
    response = reply("NOT_READY", {
        "recommendation": "NOT_READY",
        "missing_evidence": ["runs/CR-001/07-verification.txt is absent"],
        "open_risks": [],
    })
    orch = _evidence_orch(make_orch, runs_dir, response)

    st = orch.advance()

    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert st["evidence"]["recommendation"] == "NOT_READY"
    assert st["evidence"]["missing_evidence"] == [
        "runs/CR-001/07-verification.txt is absent"
    ]
    assert st["human_gates"]["release"] == "PENDING"


def test_missing_required_artifact_must_be_reported_not_ready(make_orch, runs_dir):
    response = reply("NOT_READY", {
        "recommendation": "NOT_READY",
        "missing_evidence": ["runs/CR-001/07-verification.txt is absent"],
        "open_risks": [],
    })
    orch = _evidence_orch(make_orch, runs_dir, response)
    (runs_dir / "CR-001" / "07-verification.txt").unlink()

    st = orch.advance()

    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert "runs/CR-001/07-verification.txt is absent" in st["evidence"]["missing_evidence"]


def test_missing_required_artifact_cannot_be_marked_ready(make_orch, runs_dir):
    orch = _evidence_orch(make_orch, runs_dir, EVIDENCE_READY)
    (runs_dir / "CR-001" / "07-verification.txt").unlink()

    st = orch.advance()

    assert st["status"] == "WAITING_HUMAN"
    assert "required run artifacts are missing" in st["status_reason"]


@pytest.mark.parametrize(("response", "reason"), [
    ("not a report", "evidence report unparseable"),
    (reply("READY", {"recommendation": "NOT_READY", "missing_evidence": [],
                     "open_risks": ["risk"]}), "verdict and recommendation do not match"),
    (reply("READY", {"recommendation": "READY", "missing_evidence": "unknown",
                     "open_risks": []}), "must be lists of non-empty strings"),
    (reply("READY", {"recommendation": "READY",
                     "missing_evidence": ["required result absent"], "open_risks": []}),
     "while evidence is missing"),
    (reply("NOT_READY", {"recommendation": "NOT_READY", "missing_evidence": [],
                         "open_risks": []}), "has no missing evidence or open risks"),
])
def test_invalid_evidence_never_reaches_release_gate(make_orch, runs_dir, response, reason):
    orch = _evidence_orch(make_orch, runs_dir, response)

    st = orch.advance()

    assert st["status"] == "WAITING_HUMAN"
    assert reason in st["status_reason"]
    assert st["human_gates"]["release"] == "PENDING"
