"""Deterministic evidence: traceability.md and factory-run.json (no LLM).

Both are projections of artifacts the run really produced: factory-state.json, the
approved plan, the intake report, the branch diff, the latest junit and findings.json.
Anything that is not there is written as MISSING -- never filled in or guessed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import gates, state
from .prompts import VERDICTS
from .reports import parse_report

CONSOLIDATED = ("14-evidence-summary.md", "traceability.md", "factory-run.json")
EVIDENCE_POINTERS = {"summary": "14-evidence-summary.md", "traceability": "traceability.md",
                     "run_summary": "factory-run.json"}
ALWAYS = ("00-change-request.md", "01-intake-report.md", "03-implementation-plan.md",
          "04-human-plan-approval.md", "05-coder-report.md", "06-test-analysis.md",
          "07-verification.txt", "07-junit.xml", "08-review-report.md",
          "09-security-report.md", "findings.json", "semgrep.json", "pip-audit.json",
          "secrets.json", "factory-state.json", "run-log.jsonl")
FIX_ROUND = ("11-fix-report.md", "12-re-verification.txt", "12-junit.xml", "13-re-review.md")
AUTHORIZED = ("ACCEPTED", "MODIFIED")


def required_artifacts(st: dict) -> list[str]:
    """Evidence the path this run took must have produced before the Release Gate."""
    required = list(ALWAYS)
    if any(d.get("gate") == "requirements" for d in st.get("decisions", [])):
        required.append("02-human-requirement-decision.md")
    if any(f.get("decision") or f.get("history") for f in st.get("findings", [])):
        required.append("10-human-review-decisions.md")
    if st.get("fix_round", 0) > 0:
        required += FIX_ROUND
    return required


def missing_artifacts(run_dir: Path, st: dict) -> list[str]:
    return [name for name in required_artifacts(st) if not (run_dir / name).is_file()]


# --- readers ----------------------------------------------------------------------------

def _report(run_dir: Path, name: str, agent: str) -> dict | None:
    path = run_dir / name
    if not path.is_file():
        return None
    report = parse_report(path.read_text(encoding="utf-8"), VERDICTS[agent])
    return report.data if report.ok else None


def _findings(run_dir: Path) -> list[dict]:
    path = run_dir / "findings.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("findings", [])


def latest_junit(run_dir: Path) -> Path | None:
    for name in ("12-junit.xml", "07-junit.xml"):
        if (run_dir / name).is_file():
            return run_dir / name
    return None


def _outcomes(run_dir: Path) -> dict[str, str]:
    junit = latest_junit(run_dir)
    return gates.junit_outcomes(junit) if junit else {}


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _finding_label(f: dict) -> str:
    decision = f.get("decision") or "PENDING"
    return (f"{f['id']} ({f['severity']}, {decision}, {f.get('resolution', 'OPEN')}"
            f"{', r' + str(f['round']) if f.get('round') else ''})")


def _tests_for(test_ref: str, outcomes: dict[str, str]) -> list[str]:
    hits = {k: v for k, v in outcomes.items()
            if k == test_ref or k.startswith(test_ref + "::") or k.startswith(test_ref + "[")}
    if not hits:
        return [f"{test_ref} (MISSING: not in junit)"]
    return [f"{k} ({v.upper()})" for k, v in sorted(hits.items())]


# --- traceability.md --------------------------------------------------------------------

def build_traceability(run_dir: Path, st: dict, changed: list[str]) -> str:
    plan = _report(run_dir, "03-implementation-plan.md", "planner")
    intake = _report(run_dir, "01-intake-report.md", "intake") or {}
    outcomes = _outcomes(run_dir)
    findings = _findings(run_dir)
    plan_decision = next((d for d in reversed(st.get("decisions", []))
                          if d.get("gate") == "plan"), None)
    plan_cell = (f"Plan {plan_decision['decision']} ({plan_decision['by']})"
                 if plan_decision else "Plan decision MISSING")
    junit = latest_junit(run_dir)
    lines = [f"# Traceability - {st['change_id']}", "",
             "Generated deterministically from factory-state.json, 03-implementation-plan.md, "
             f"01-intake-report.md, the branch diff, {junit.name if junit else 'NO junit'} and "
             "findings.json. MISSING means the run did not produce that evidence.", "",
             f"- Branch: `{st.get('branch')}`  base `{st.get('base_commit')}`  "
             f"head `{st.get('head_commit')}`",
             f"- Status: {st['status']}", "",
             "| Requirement / AC | Task | Code | Test | Review/Security evidence | "
             "Human decision |", "|---|---|---|---|---|---|"]
    if plan is None:
        lines += ["| MISSING | MISSING (plan unparseable or absent) | | | | |"]
        tasks = []
    else:
        tasks = [t for t in plan.get("tasks", []) if isinstance(t, dict)]
    linked, covered_files, planned_reqs = set(), set(), set()
    for task in tasks:
        files = [str(f) for f in task.get("files") or []]
        covered_files |= set(files)
        code = [f if f in changed else f"{f} (not changed)" for f in files] or \
            ["MISSING (task lists no files)"]
        tests = [t for ref in task.get("tests") or [] for t in _tests_for(str(ref), outcomes)] \
            or ["MISSING (task lists no tests)"]
        for req in task.get("requirements") or ["MISSING (task cites no requirement)"]:
            planned_reqs.add(req)
            related = [f for f in findings
                       if f.get("requirement") == req or (f.get("file") and f["file"] in files)]
            linked |= {f["id"] for f in related}
            decisions = [plan_cell] + [f"{f['id']} {f.get('decision') or 'PENDING'} "
                                       f"({f.get('decided_by') or '-'})" for f in related]
            lines.append("| " + " | ".join(_cell(c) for c in (
                req, task.get("id", "MISSING"), "<br>".join(code), "<br>".join(tests),
                "<br>".join(_finding_label(f) for f in related) or "none",
                "<br>".join(decisions))) + " |")
    intake_reqs = [*intake.get("change_acceptance_criteria", []),
                   *intake.get("requirements", [])]
    gaps = {
        "Requirements/AC named by Intake without a task":
            [r for r in intake_reqs if r not in planned_reqs],
        "Changed files not covered by any task": [f for f in changed if f not in covered_files],
        "Planned tests not found in junit": sorted({
            t for task in tasks for ref in task.get("tests") or []
            for t in _tests_for(str(ref), outcomes) if "MISSING" in t}),
        "Findings not linked to a requirement or task file": [
            _finding_label(f) for f in findings if f["id"] not in linked],
    }
    lines += ["", "## Gaps (reported, never filled in)"]
    for title, items in gaps.items():
        lines.append(f"- {title}: {', '.join(map(str, items)) if items else 'none'}")
    return "\n".join(lines) + "\n"


# --- factory-run.json (format of section 14, plus the run's audit data) -----------------

def _open(findings: list[dict], source: str) -> list[dict]:
    """Findings still open: not resolved by a fix and not rejected by the human."""
    return [f for f in findings if f["source"] == source
            and f.get("resolution") != "RESOLVED" and f.get("decision") != "REJECTED"]


def _status(findings: list[dict], source: str) -> str:
    blocking = [f for f in _open(findings, source)
                if f.get("decision") is None or f.get("decision") in AUTHORIZED]
    return "CHANGES" if blocking else "PASS"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_run_summary(run_dir: Path, st: dict, changed: list[str]) -> dict:
    findings = _findings(run_dir)
    gates_ = st["human_gates"]

    def count(source: str, severity: str) -> int:
        return sum(f["severity"] == severity for f in _open(findings, source))

    verification = {k: st["verification"].get(k) for k in (
        "status", "tests", "failed", "lint", "integrity", "tests_before", "round",
        "base_commit", "head_commit", "tests_before_base_commit")
        if k in st["verification"]}
    verification["source"] = st["verification"].get("source", "07-verification.txt")
    return {
        "change_id": st["change_id"],
        "status": st["status"],
        "requirements": st["requirements"],
        "plan": st["plan"],
        "implementation": st["implementation"],
        "test_analysis": st["test_analysis"],
        "verification": verification,
        "review": {"status": _status(findings, "reviewer"),
                   "must_fix": count("reviewer", "MUST FIX"),
                   "should_fix": count("reviewer", "SHOULD FIX"),
                   "optional": count("reviewer", "OPTIONAL")},
        "security": {"status": _status(findings, "security"),
                     "high": count("security", "HIGH"), "medium": count("security", "MEDIUM"),
                     "low": count("security", "LOW"),
                     "scanners": st["security"].get("scanners", {}),
                     "rescan": st["security"].get("rescan", {})},
        "evidence": {**EVIDENCE_POINTERS, "status": "PENDING", "missing": [],
                     **st.get("evidence", {})},
        "human_gates": {"product_owner": gates_["requirements"], "tech_lead": gates_["plan"],
                        "reviewer": gates_["review"], "release_manager": gates_["release"]},
        "branch": st["branch"],
        "base_commit": st.get("base_commit"),
        "head_commit": st.get("head_commit"),
        "base_migrations": st.get("base_migrations", []),
        "changed_files": changed,
        "fix_rounds": {"used": st.get("fix_round", 0), "max": st.get("max_fix_rounds")},
        "findings": [{**{k: f.get(k) for k in ("id", "source", "severity", "round",
                                               "decision", "decided_by", "resolution")},
                      "history": f.get("history") or []}
                     for f in findings],
        "decisions": [{k: d.get(k) for k in ("gate", "decision", "finding", "by", "at",
                                             "reason") if k in d}
                      for d in st.get("decisions", [])],
        "metrics": st["metrics"],
        "artifacts": {p.name: _sha(p) for p in sorted(run_dir.iterdir())
                      if p.is_file() and p.name != "factory-run.json"
                      and not p.name.endswith(".tmp")},
        "generated_at": state.now(),
    }
