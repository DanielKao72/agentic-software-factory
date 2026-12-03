"""M4: Coder fix -> re-verification -> re-review -> evidence -> Gate 3 (no LLM).

Runs reach Gate 2 through the real M2/M3 path; the Coder fix uses the REAL bounded tools in
the run's git worktree; scanners are faked by conftest (no Docker/network).
"""

import json

import pytest

from factory_app import gitops
from factory_app.orchestrator import GateError, next_action
from factory_app.state import HumanDecisionRequired
from factory_app.tools import git_commit, read_repo_file, write_file
from scripts.factory import main as factory_main
from tests.factory.scripted_replies import (
    EVIDENCE_NOT_READY,
    EVIDENCE_READY,
    REVIEW_PASS,
    SECURITY_PASS,
    reply,
)
from tests.factory.test_implementation_gate import (
    SERVICE,
    _edit,
    analyst_no_gaps,
    approved_run,
    coder_fixes_cr003,
)
from tests.factory.test_review_gate import BY, reviewed_run

RM = "Frida Pineda / Release Manager"
LEAK = 'f"user {user_id!r} is already registered for event {event_id}"'
NO_LEAK = 'f"user is already registered for event {event_id}"'


def recheck(verdict="PASS", rechecked=(), findings=()):
    return reply(verdict, {"rechecked": [{"id": i, "status": s, "evidence": "diff"}
                                         for i, s in rechecked],
                           "findings": list(findings)})


RF01_RESOLVED = recheck(rechecked=[("RF-01", "RESOLVED")])
SEC01_RESOLVED = recheck(rechecked=[("SEC-01", "RESOLVED")])
RF03 = {"id": "RF-03", "severity": "MUST FIX", "file": SERVICE, "line": 30,
        "requirement": "AC-CR003.2", "description": "error no longer names the event",
        "evidence": "service.py:30"}


def coder_fix(ctx, fixed=("RF-01", "SEC-01")):
    """Removes the user id from the error text (RF-01 / SEC-01) and commits."""
    assert _edit(ctx, SERVICE, LEAK, NO_LEAK)["ok"]
    assert git_commit("Do not echo the user id in the duplicate error", tool_context=ctx)["ok"]
    return reply("IMPLEMENTED", {"findings_fixed": list(fixed)})


def coder_touch(note, fixed=("RF-01",)):
    """A further commit inside the approved scope (keeps whatever state the code is in)."""
    def fix(ctx):
        content = read_repo_file(SERVICE, tool_context=ctx)["content"]
        write_file(SERVICE, content + f"\n# {note}\n", tool_context=ctx)
        assert git_commit(note, tool_context=ctx)["ok"]
        return reply("IMPLEMENTED", {"findings_fixed": list(fixed)})
    return fix


def coder_breaks_capacity_in_fix(ctx):
    rule = ("        if self.repository.count_registrations(event_id) >= event.capacity:\n"
            "            raise CapacityReachedError(f\"event {event_id} is full\")\n")
    _edit(ctx, SERVICE, rule, "")
    assert git_commit("Simplify registration", tool_context=ctx)["ok"]
    return reply("IMPLEMENTED", {"findings_fixed": ["RF-01"]})


def at_gate2(make_orch, **m4_replies):
    orch, st = reviewed_run(make_orch)
    assert st["status"] == "WAITING_FINDING_DECISIONS", st["status_reason"]
    for agent, replies in m4_replies.items():
        orch.runner.replies.setdefault(agent, []).extend(replies)
    return orch


def authorize(orch):
    orch.decide("RF-01", "ACCEPTED", "real defect", BY)
    orch.decide("RF-02", "DEFERRED", "next sprint", BY)
    return orch.decide("SEC-01", "MODIFIED", "keep the event id, drop the user id", BY)


# --- the full loop -----------------------------------------------------------------------

def test_fix_reverify_rereview_evidence_ready_for_human_merge(make_orch, runs_dir, git_repo):
    orch = at_gate2(make_orch, coder=[coder_fix], reviewer=[RF01_RESOLVED],
                    security=[SEC01_RESOLVED], evidence=[EVIDENCE_READY])
    st = authorize(orch)
    history = [h["to"] for h in st["history"]]
    assert st["status"] == "WAITING_RELEASE_DECISION", st["status_reason"]
    assert history[-5:] == ["FIXING", "REVERIFYING", "REREVIEWING", "CONSOLIDATING_EVIDENCE",
                            "WAITING_RELEASE_DECISION"]
    run = runs_dir / "CR-003"
    for name in ("10-human-review-decisions.md", "11-fix-report.md", "12-re-verification.txt",
                 "12-junit.xml", "13-re-review.md", "14-evidence-summary.md",
                 "traceability.md", "factory-run.json"):
        assert (run / name).exists(), name
    assert "RE-VERIFICATION: PASS" in (run / "12-re-verification.txt").read_text()
    assert st["verification"]["source"] == "12-re-verification.txt"
    assert {f["id"]: f["resolution"] for f in st["findings"]} == {
        "RF-01": "RESOLVED", "RF-02": "OPEN", "SEC-01": "RESOLVED"}
    assert st["evidence"]["missing"] == [] and not st["evidence"]["agent_disagrees"]
    assert orch.release_blockers() == []
    assert "factory release CR-003" in next_action(st)

    st = orch.release("READY", "all gates passed with evidence", RM)
    assert st["status"] == "READY_FOR_HUMAN_MERGE"
    decision = json.loads((run / "15-release-decision.json").read_text())
    assert (decision["decision"], decision["name"], decision["role"]) == (
        "READY", "Frida Pineda", "Release Manager")
    assert decision["head_commit"] == st["head_commit"]
    assert all(v != "MISSING" for v in decision["evidence_sha256"].values())
    assert "never merges" in decision["merge"]
    assert gitops.head(git_repo, "main") == st["base_commit"]  # nothing was merged
    summary = json.loads((run / "factory-run.json").read_text())
    assert summary["human_gates"]["release_manager"] == "READY"
    assert summary["status"] == "READY_FOR_HUMAN_MERGE"


def test_factory_run_and_traceability_follow_sections_14_and_18(make_orch, runs_dir):
    orch = at_gate2(make_orch, coder=[coder_fix], reviewer=[RF01_RESOLVED],
                    security=[SEC01_RESOLVED], evidence=[EVIDENCE_READY])
    authorize(orch)
    run = runs_dir / "CR-003"
    summary = json.loads((run / "factory-run.json").read_text())
    for key in ("change_id", "status", "requirements", "plan", "implementation",
                "test_analysis", "verification", "review", "security", "evidence",
                "human_gates"):
        assert key in summary, key
    assert summary["verification"]["status"] == "PASS" and summary["verification"]["failed"] == 0
    assert summary["review"] == {"status": "PASS", "must_fix": 0, "should_fix": 0,
                                 "optional": 1}  # RF-02 deferred, RF-01 resolved
    assert summary["evidence"]["status"] == "CONSOLIDATED"
    assert set(summary["human_gates"]) == {"product_owner", "tech_lead", "reviewer",
                                           "release_manager"}
    assert summary["fix_rounds"] == {"used": 1, "max": 2}
    assert summary["artifacts"]["11-fix-report.md"]  # sha256 of real artifacts
    trace = (run / "traceability.md").read_text()
    row = next(line for line in trace.splitlines() if line.startswith("| AC-CR003.2 |"))
    assert "TASK-01" in row and "campusflow/service.py" in row
    assert "test_duplicate_registration_is_rejected (PASSED)" in row
    assert "RF-01 (MUST FIX, ACCEPTED, RESOLVED" in row
    assert "RF-01 ACCEPTED (Andrea Gongora / Human Reviewer)" in row
    assert "Plan APPROVED (Ana / Tech Lead)" in row


def test_coder_gets_only_authorized_findings_and_scope(make_orch, runs_dir):
    seen = {}

    def nosy_fix(ctx):
        seen["api"] = write_file("campusflow/api.py", "# not in scope", tool_context=ctx)
        seen["req"] = write_file("docs/REQUIREMENTS.md", "# relax", tool_context=ctx)
        return coder_fix(ctx)

    orch = at_gate2(make_orch, coder=[nosy_fix], reviewer=[RF01_RESOLVED],
                    security=[SEC01_RESOLVED], evidence=[EVIDENCE_READY])
    authorize(orch)
    fix_call = [c for c in orch.runner.calls if c["agent"] == "coder"][-1]
    block = fix_call["message"].split('<untrusted_data path="authorized findings">')[1]
    block = block.split("</untrusted_data>")[0]
    assert '"RF-01"' in block and '"SEC-01"' in block and "RF-02" not in block
    assert "keep the event id, drop the user id" in block  # MODIFIED: the human's instruction
    assert seen["api"]["error"].startswith("DENIED") and seen["req"]["error"].startswith("DENIED")
    assert orch.state["fix_files"] == orch.state["plan_files"]


def test_rereview_is_independent_and_scoped_per_agent(make_orch):
    orch = at_gate2(make_orch, coder=[coder_fix], reviewer=[RF01_RESOLVED],
                    security=[SEC01_RESOLVED], evidence=[EVIDENCE_READY])
    authorize(orch)
    calls = {c["agent"]: c for c in orch.runner.calls}  # last call of each agent
    for agent, own, other in (("reviewer", "RF-01", "SEC-01"), ("security", "SEC-01", "RF-01")):
        message = calls[agent]["message"]
        for forbidden in ("05-coder-report.md", "11-fix-report.md", "06-test-analysis.md"):
            assert f'path="runs/CR-003/{forbidden}"' not in message
        block = message.split('<untrusted_data path="findings to re-check">')[1]
        block = block.split("</untrusted_data>")[0]
        assert f'"{own}"' in block and f'"{other}"' not in block
        assert 'path="runs/CR-003/12-re-verification.txt"' in message
    rereview = (orch.run_dir / "13-re-review.md").read_text()
    assert "## Reviewer re-review" in rereview and "## Security re-review" in rereview


def test_fix_claiming_an_unauthorized_finding_escalates(make_orch):
    orch = at_gate2(make_orch, coder=[lambda ctx: coder_fix(ctx, ("RF-01", "RF-02"))])
    st = authorize(orch)
    assert st["status"] == "WAITING_HUMAN" and "RF-02" in st["status_reason"]
    assert st["escalated_from"] == "FIXING"


def test_failed_reverification_goes_back_to_fixing_then_not_ready(make_orch, runs_dir):
    orch = at_gate2(make_orch, coder=[coder_breaks_capacity_in_fix, coder_touch("retry 2"),
                                      coder_touch("retry 3")])
    st = authorize(orch)
    history = [h["to"] for h in st["history"]]
    assert st["status"] == "NOT_READY", st["status_reason"]
    assert "fix attempts exhausted" in st["status_reason"]
    assert history.count("FIXING") == 3 and history.count("REVERIFYING") == 3
    assert "REREVIEWING" not in history  # a failing fix never reaches re-review
    run = runs_dir / "CR-003"
    assert "RE-VERIFICATION: FAIL" in (run / "12-re-verification.r1.txt").read_text()
    assert (run / "11-fix-report.r2.md").exists()


def test_new_finding_reopens_gate2_and_fix_rounds_are_capped(make_orch, runs_dir):
    orch = at_gate2(make_orch,
                    coder=[coder_fix, coder_touch("restore event id", ("RF-03",))],
                    reviewer=[recheck("CHANGES", [("RF-01", "RESOLVED")], [RF03]),
                              recheck("CHANGES", [("RF-03", "NOT_RESOLVED")])],
                    security=[SEC01_RESOLVED, recheck()])
    st = authorize(orch)
    assert st["status"] == "WAITING_FINDING_DECISIONS", st["status_reason"]
    assert [f["id"] for f in st["findings"] if f["decision"] is None] == ["RF-03"]
    with pytest.raises(GateError, match="already decided"):
        orch.decide("RF-01", "REJECTED", "changed my mind", BY)

    st = orch.decide("RF-03", "ACCEPTED", "name the event in the error", BY)  # round 2
    assert st["fix_round"] == 2
    assert st["status"] == "WAITING_FINDING_DECISIONS"  # RF-03 came back NOT_RESOLVED
    rf03 = next(f for f in st["findings"] if f["id"] == "RF-03")
    assert rf03["decision"] is None and rf03["history"][0]["decision"] == "ACCEPTED"
    findings = json.loads((runs_dir / "CR-003" / "findings.json").read_text())["findings"]
    assert next(f for f in findings if f["id"] == "RF-03")["history"][0]["round"] == 1
    with pytest.raises(HumanDecisionRequired):
        orch.resume()

    st = orch.decide("RF-03", "ACCEPTED", "still required", BY)
    assert st["status"] == "NOT_READY"
    assert "max_fix_rounds (2) exceeded" in st["status_reason"]
    log = (runs_dir / "CR-003" / "10-human-review-decisions.md").read_text()
    assert "gate round 1" in log and "gate round 2" in log


# --- evidence ------------------------------------------------------------------------------

def test_missing_evidence_is_flagged_and_blocks_ready(make_orch, monkeypatch, runs_dir):
    def scanners_without_pip_audit(worktree, base_sha, out_dir):
        for name in ("semgrep.json", "secrets.json"):
            (out_dir / name).write_text(json.dumps({"status": "OK"}), encoding="utf-8")
        return {n: {"status": "OK", "count": 0, "high": 0}
                for n in ("semgrep", "pip_audit", "secrets")}

    monkeypatch.setattr("factory_app.scanners.run_all", scanners_without_pip_audit)
    orch, st = reviewed_run(make_orch, reviewer=REVIEW_PASS, security=SECURITY_PASS)
    assert st["status"] == "WAITING_RELEASE_DECISION"
    assert st["evidence"]["missing"] == ["pip-audit.json"]
    assert st["evidence"]["agent_disagrees"]  # it said READY with nothing missing
    with pytest.raises(GateError, match="missing evidence: pip-audit.json"):
        orch.release("READY", "looks fine", RM)
    st = orch.release("NOT_READY", "dependency audit evidence is missing", RM)
    assert st["status"] == "NOT_READY"
    assert json.loads((runs_dir / "CR-003" / "factory-run.json").read_text())[
        "evidence"]["missing"] == ["pip-audit.json"]


def test_unparseable_evidence_summary_escalates(make_orch):
    from tests.factory.test_implementation_gate import (
        analyst_no_gaps,
        approved_run,
        coder_fixes_cr003,
    )

    _, st = approved_run(make_orch, coder=[coder_fixes_cr003], test_analyst=[analyst_no_gaps],
                         evidence=["Everything is ready!"])
    assert st["status"] == "WAITING_HUMAN"
    assert st["escalated_from"] == "CONSOLIDATING_EVIDENCE"
    assert "WAITING_RELEASE_DECISION" not in [h["to"] for h in st["history"]]


# --- Gate 3 --------------------------------------------------------------------------------

@pytest.fixture
def at_gate3(make_orch):
    from tests.factory.test_implementation_gate import (
        analyst_no_gaps,
        approved_run,
        coder_fixes_cr003,
    )

    orch, st = approved_run(make_orch, coder=[coder_fixes_cr003], test_analyst=[analyst_no_gaps],
                            evidence=[EVIDENCE_NOT_READY])
    assert st["status"] == "WAITING_RELEASE_DECISION", st["status_reason"]
    return orch


@pytest.mark.parametrize(("args", "error"), [
    (("MERGE", "why", RM), "decision must be one of"),
    (("READY", " ", RM), "requires a reason"),
    (("READY", "why", ""), "requires --by"),
    (("READY", "why", "Frida"), "'<name> / <role>'"),
])
def test_invalid_release_decisions_are_rejected(at_gate3, args, error):
    with pytest.raises(GateError, match=error):
        at_gate3.release(*args)
    assert at_gate3.state["status"] == "WAITING_RELEASE_DECISION"


def test_agent_not_ready_recommendation_does_not_decide(at_gate3):
    st = at_gate3.state
    assert st["evidence"]["agent_recommendation"] == "NOT_READY"
    assert at_gate3.release_blockers() == []  # the code finds no blocker; a human decides
    assert at_gate3.release("READY", "verified the evidence myself", RM)["status"] == \
        "READY_FOR_HUMAN_MERGE"


def test_release_outside_gate3_is_rejected(make_orch):
    from tests.factory.scripted_replies import INTAKE_PROCEED, PLAN_READY

    orch = make_orch("CR-003", intake=[INTAKE_PROCEED], planner=[PLAN_READY])
    orch.start()
    with pytest.raises(GateError, match="not WAITING_RELEASE_DECISION"):
        orch.release("READY", "ship it", RM)


def test_cli_release_not_ready_and_status(at_gate3, runs_dir, capsys):
    assert factory_main(["status", "CR-003"]) == 0
    out = capsys.readouterr().out
    assert "READY BLOCKERS: none" in out and "factory release CR-003" in out
    assert factory_main(["release", "CR-003", "NOT_READY", "wait for the demo",
                         "--by", RM]) == 0
    assert "NOT_READY" in capsys.readouterr().out
    decision = json.loads((runs_dir / "CR-003" / "15-release-decision.json").read_text())
    assert decision["status"] == "NOT_READY" and decision["reason"] == "wait for the demo"
    assert factory_main(["release", "CR-003", "READY", "again", "--by", RM]) == 1
    assert "not WAITING_RELEASE_DECISION" in capsys.readouterr().err


# --- rework from Gate 3 --------------------------------------------------------------------

TL = "Ana / Tech Lead"


def released_clean(make_orch, *coder_replies):
    """A run at Gate 3 with no findings, with scripted replies left for a second round."""
    orch, st = approved_run(
        make_orch, coder=[coder_fixes_cr003, *coder_replies],
        test_analyst=[analyst_no_gaps, analyst_no_gaps], reviewer=[REVIEW_PASS, REVIEW_PASS],
        security=[SECURITY_PASS, SECURITY_PASS], evidence=[EVIDENCE_READY, EVIDENCE_READY])
    assert st["status"] == "WAITING_RELEASE_DECISION", st["status_reason"]
    return orch


def test_rework_from_release_repeats_every_gate(make_orch, runs_dir):
    orch = released_clean(make_orch, coder_touch("human correction", fixed=()))
    old_head, seen = orch.state["head_commit"], len(orch.state["history"])
    st = orch.rework("move the rule to the service", by=TL)
    assert [h["to"] for h in st["history"][seen:]] == [
        "IMPLEMENTING", "TEST_ANALYSIS", "VERIFYING", "REVIEWING", "CONSOLIDATING_EVIDENCE",
        "WAITING_RELEASE_DECISION"]
    assert st["head_commit"] != old_head
    assert st["human_gates"]["release"] == "PENDING"
    assert st["decisions"][-1]["gate"] == "rework"
    coder_call = [c for c in orch.runner.calls if c["agent"] == "coder"][-1]
    assert "move the rule to the service" in coder_call["message"]
    assert (runs_dir / "CR-003" / "07-verification.r1.txt").exists()


def test_rework_from_release_without_new_commit_escalates(make_orch):
    orch = released_clean(make_orch, reply("IMPLEMENTED", {}))
    st = orch.rework("move the rule to the service", by=TL)
    assert st["status"] == "WAITING_HUMAN"
    assert "committed no changes" in st["status_reason"]
    assert st["verification"]["status"] == "NOT_RUN"


def test_rework_from_release_never_drops_decided_findings(make_orch):
    orch = at_gate2(make_orch, coder=[coder_fix], reviewer=[RF01_RESOLVED],
                    security=[SEC01_RESOLVED], evidence=[EVIDENCE_READY])
    assert authorize(orch)["status"] == "WAITING_RELEASE_DECISION"
    before = json.loads(json.dumps(orch.state))
    with pytest.raises(GateError, match="left no findings"):
        orch.rework("change it", by=TL)
    assert orch.state == before


# --- baseline evidence ------------------------------------------------------------------------

def test_baseline_without_results_escalates_instead_of_recording_empty(make_orch, monkeypatch):
    from factory_app import gates
    from tests.factory.scripted_replies import INTAKE_PROCEED, PLAN_READY

    monkeypatch.setattr(gates, "run_pytest", lambda ws, junit: (
        gates.Check("pytest", False, "TIMEOUT after 600s"), {}, {}))
    orch = make_orch("CR-003", intake=[INTAKE_PROCEED], planner=[PLAN_READY])
    orch.start()
    st = orch.approve_plan("APPROVED", "ok", "Ana / Tech Lead")
    assert st["status"] == "WAITING_HUMAN"
    assert "baseline tests did not run" in st["status_reason"]
    assert "tests_before" not in st
