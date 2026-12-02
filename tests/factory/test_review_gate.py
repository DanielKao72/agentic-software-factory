"""M3: independent Reviewer + Security, consolidated findings, Gate 2 per finding (no LLM).

Runs reach review through the real M2 path (Coder -> Test Analyst -> verification gate)
in a throwaway git worktree; scanners are faked by conftest (no Docker/network).
"""

import json

import pytest

from factory_app.orchestrator import GateError, next_action
from factory_app.state import HumanDecisionRequired
from factory_app.tools import read_repo_file, run_security_scans, write_file
from scripts.factory import main as factory_main
from tests.factory.scripted_replies import (
    INTAKE_PROCEED,
    PLAN_READY,
    REVIEW_CHANGES,
    REVIEW_PASS,
    SECURITY_CHANGES,
    SECURITY_PASS,
    reply,
)
from tests.factory.test_implementation_gate import (
    analyst_no_gaps,
    approved_run,
    coder_fixes_cr003,
)

BY = "Andrea Gongora / Human Reviewer"


def reviewed_run(make_orch, reviewer=REVIEW_CHANGES, security=SECURITY_CHANGES):
    return approved_run(make_orch, coder=[coder_fixes_cr003], test_analyst=[analyst_no_gaps],
                        reviewer=[reviewer], security=[security])


@pytest.fixture
def at_gate2(make_orch):
    orch, st = reviewed_run(make_orch)
    assert st["status"] == "WAITING_FINDING_DECISIONS", st["status_reason"]
    return orch


# --- review stage ------------------------------------------------------------------------

def test_findings_from_both_agents_stop_at_gate2(at_gate2, runs_dir):
    st = at_gate2.state
    assert [f["id"] for f in st["findings"]] == ["RF-01", "RF-02", "SEC-01"]
    assert st["review"] == {"status": "changes", "must_fix": 1, "should_fix": 0,
                            "optional": 1}
    assert (st["security"]["medium"], st["security"]["high"]) == (1, 0)
    assert st["security"]["scanners"]["semgrep"]["status"] == "OK"
    assert st["human_gates"]["review"] == "PENDING"
    run = runs_dir / "CR-003"
    for name in ("08-review-report.md", "09-security-report.md", "findings.json",
                 "semgrep.json", "pip-audit.json", "secrets.json"):
        assert (run / name).exists(), name
    findings = json.loads((run / "findings.json").read_text())
    assert findings["head_commit"] == st["head_commit"]
    assert all(f["decision"] is None for f in findings["findings"])
    assert "factory decide CR-003" in next_action(st)


def test_no_findings_skips_gate2(make_orch):
    _, st = reviewed_run(make_orch, reviewer=REVIEW_PASS, security=SECURITY_PASS)
    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert "CONSOLIDATING_EVIDENCE" in [h["to"] for h in st["history"]]
    assert st["human_gates"]["review"] == "NOT_NEEDED"
    assert "factory release CR-003" in next_action(st)


def test_reviewer_and_security_are_independent(at_gate2):
    calls = {c["agent"]: c for c in at_gate2.runner.calls}
    reviewer, security = calls["reviewer"]["message"], calls["security"]["message"]

    def given(name):  # a run artifact handed to the agent as a data block
        return f'<untrusted_data path="runs/CR-003/{name}"'

    for forbidden in ("05-coder-report.md", "06-test-analysis.md", "09-security-report.md"):
        assert given(forbidden) not in reviewer
    for forbidden in ("05-coder-report.md", "06-test-analysis.md", "08-review-report.md"):
        assert given(forbidden) not in security
    assert given("00-change-request.md") in reviewer  # the check above can match
    # Both judge the real diff and the raw verification output, not claims.
    for message in (reviewer, security):
        assert "git diff main...factory/CR-003" in message
        assert "DuplicateRegistrationError" in message
        assert given("07-verification.txt") in message
    assert given("semgrep.json") in security and given("semgrep.json") not in reviewer


def test_reviewer_tools_cannot_read_coder_report_write_or_scan(make_orch):
    seen = {}

    def nosy_reviewer(ctx):
        seen["read"] = read_repo_file("runs/CR-003/05-coder-report.md", tool_context=ctx)
        seen["write"] = write_file("campusflow/service.py", "# approved", tool_context=ctx)
        seen["scan"] = run_security_scans(tool_context=ctx)
        seen["diff_ok"] = read_repo_file("campusflow/service.py", tool_context=ctx)["ok"]
        return REVIEW_PASS

    _, st = reviewed_run(make_orch, reviewer=nosy_reviewer, security=SECURITY_PASS)
    assert seen["read"]["error"].startswith("DENIED")
    assert seen["write"]["error"].startswith("DENIED")
    assert seen["scan"]["error"].startswith("DENIED")
    assert seen["diff_ok"]  # it can still read the code under review
    assert st["status"] == "WAITING_RELEASE_DECISION"


BAD_FINDING = {"id": "RF-01", "severity": "MUST FIX", "description": "x"}


@pytest.mark.parametrize(("reviewer", "reason"), [
    ("Looks good to me!", "insufficient_evidence: reviewer report unparseable"),
    (reply("CHANGES", {"findings": []}), "CHANGES without any finding"),
    (reply("CHANGES", {"findings": [BAD_FINDING, BAD_FINDING]}), "duplicate finding id"),
    (reply("CHANGES", {"findings": [{**BAD_FINDING, "id": "R-1"}]}), "invalid finding id"),
    (reply("CHANGES", {"findings": [{**BAD_FINDING, "severity": "CRITICAL"}]}),
     "severity 'CRITICAL'"),
    (reply("CHANGES", {"findings": [{**BAD_FINDING, "description": " "}]}),
     "missing description"),
    (reply("CHANGES", {"findings": [{**BAD_FINDING, "id": "SEC-01"}]}), "invalid finding id"),
    (reply("ESCALATE", {"reason": "requirements conflict"}), "reviewer escalated"),
])
def test_unusable_review_escalates_instead_of_passing(make_orch, reviewer, reason):
    _, st = reviewed_run(make_orch, reviewer=reviewer, security=SECURITY_PASS)
    assert st["status"] == "WAITING_HUMAN"
    assert reason in st["status_reason"]
    assert "WAITING_FINDING_DECISIONS" not in [h["to"] for h in st["history"]]


def test_security_finding_with_reviewer_prefix_is_rejected(make_orch):
    bad = reply("CHANGES", {"findings": [{"id": "RF-09", "severity": "HIGH",
                                          "description": "x"}]})
    _, st = reviewed_run(make_orch, reviewer=REVIEW_PASS, security=bad)
    assert st["status"] == "WAITING_HUMAN" and "security" in st["status_reason"]


# --- Gate 2 --------------------------------------------------------------------------------

def test_every_finding_needs_a_decision(at_gate2, runs_dir):
    st = at_gate2.decide("rf-01", "ACCEPTED", "Do not echo user ids", BY)
    assert st["status"] == "WAITING_FINDING_DECISIONS"
    assert "2 finding(s) still need a decision" in st["status_reason"]
    assert st["decisions"][-1]["finding"] == "RF-01"
    with pytest.raises(HumanDecisionRequired):
        at_gate2.resume()
    data = json.loads((runs_dir / "CR-003" / "findings.json").read_text())
    rf01 = next(f for f in data["findings"] if f["id"] == "RF-01")
    assert (rf01["decision"], rf01["decided_by"]) == ("ACCEPTED", BY)
    log = (runs_dir / "CR-003" / "10-human-review-decisions.md").read_text()
    assert "RF-01" in log and "Do not echo user ids" in log


def test_accepted_findings_go_to_fixing(at_gate2):
    # The Coder (M4) stops at once, so the run is observed right after entering FIXING.
    at_gate2.runner.replies["coder"] = [reply("ESCALATE", {"reason": "stop here"})]
    at_gate2.decide("RF-01", "ACCEPTED", "real defect", BY)
    at_gate2.decide("RF-02", "DEFERRED", "next sprint", BY)
    st = at_gate2.decide("SEC-01", "MODIFIED", "log the id instead of returning it", BY)
    assert [h["to"] for h in st["history"]][-2:] == ["FIXING", "WAITING_HUMAN"]
    assert st["escalated_from"] == "FIXING"
    assert st["authorized_findings"] == ["RF-01", "SEC-01"]
    assert st["fix_round"] == 1
    assert st["human_gates"]["review"] == "DECIDED"
    assert st["metrics"]["human_interventions"] >= 4  # plan + three findings


def test_nothing_authorized_goes_to_evidence(at_gate2):
    at_gate2.decide("RF-01", "REJECTED", "false positive: message is internal", BY)
    at_gate2.decide("RF-02", "DEFERRED", "next sprint", BY)
    st = at_gate2.decide("SEC-01", "REJECTED", "same as RF-01", BY)
    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert "CONSOLIDATING_EVIDENCE" in [h["to"] for h in st["history"]]
    assert st["authorized_findings"] == []


@pytest.mark.parametrize(("args", "error"), [
    (("RF-99", "ACCEPTED", "why", BY), "unknown finding 'RF-99'"),
    (("RF-01", "MAYBE", "why", BY), "decision must be one of"),
    (("RF-01", "ACCEPTED", "  ", BY), "requires a reason"),
    (("RF-01", "ACCEPTED", "why", ""), "requires --by"),
])
def test_invalid_decisions_are_rejected(at_gate2, args, error):
    with pytest.raises(GateError, match=error):
        at_gate2.decide(*args)
    assert all(f["decision"] is None for f in at_gate2.state["findings"])


def test_a_decision_cannot_be_overwritten(at_gate2):
    at_gate2.decide("RF-01", "ACCEPTED", "real defect", BY)
    with pytest.raises(GateError, match="already decided"):
        at_gate2.decide("RF-01", "REJECTED", "changed my mind", BY)


def test_decide_outside_gate2_is_rejected(make_orch):
    orch = make_orch("CR-003", intake=[INTAKE_PROCEED], planner=[PLAN_READY])
    orch.start()
    with pytest.raises(GateError, match="not WAITING_FINDING_DECISIONS"):
        orch.decide("RF-01", "ACCEPTED", "why", BY)


def test_cli_decide_and_status_list_pending_findings(at_gate2, capsys):
    assert factory_main(["status", "CR-003"]) == 0
    out = capsys.readouterr().out
    assert "PENDING FINDINGS" in out and "SEC-01" in out and "MUST FIX" in out
    assert factory_main(["decide", "CR-003", "RF-01", "ACCEPTED", "real defect",
                         "--by", BY]) == 0
    out = capsys.readouterr().out
    assert "RF-01" not in out.split("PENDING FINDINGS")[-1] and "RF-02" in out
    assert factory_main(["decide", "CR-003", "RF-77", "ACCEPTED", "x", "--by", BY]) == 1
    assert "unknown finding" in capsys.readouterr().err
