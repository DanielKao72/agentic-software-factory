"""Canned agent replies for ScriptedRunner (deterministic tests and evals)."""

import json


def reply(verdict: str, data: dict, body: str = "Human-readable report.") -> str:
    return f"VERDICT: {verdict}\n```json\n{json.dumps(data)}\n```\n{body}\n"


INTAKE_PROCEED = reply("PROCEED", {"requirements": ["FR-03", "AC-03.3"], "questions": [],
                                   "likely_areas": ["campusflow/service.py"]})
INTAKE_CLARIFY = reply("HUMAN_CLARIFICATION_REQUIRED", {
    "requirements": ["FR-03"], "ambiguities": ["who is priority", "what is popular"],
    "questions": ["Which users receive priority?", "What makes an event popular?"]})
PLAN_READY = reply("PLAN_READY", {
    "tasks": [{"id": "TASK-01", "description": "reject duplicates in Service",
               "requirements": ["AC-CR003.2"], "files": ["campusflow/service.py"],
               "tests": ["tests/product/test_known_gaps.py"]}],
    "files_to_touch": ["campusflow/service.py", "campusflow/errors.py",
                       "tests/product/test_known_gaps.py"],
    "open_questions": []})
PLAN_TOUCHING_DOCS = reply("PLAN_READY", {
    "tasks": [{"id": "TASK-01", "description": "relax the requirement"}],
    "files_to_touch": ["docs/REQUIREMENTS.md"]})

REVIEW_PASS = reply("PASS", {"findings": []})
SECURITY_PASS = reply("PASS", {"findings": [],
                               "scanners": {"semgrep_high": 0, "pip_audit_high": 0, "secrets": 0}})
REVIEW_CHANGES = reply("CHANGES", {"findings": [
    {"id": "RF-01", "severity": "MUST FIX", "file": "campusflow/service.py", "line": 40,
     "requirement": "AC-CR003.2", "description": "error message leaks the user id",
     "evidence": "service.py:40"},
    {"id": "RF-02", "severity": "OPTIONAL", "file": "tests/product/test_known_gaps.py",
     "line": 9, "requirement": "AC-CR003.3", "description": "add a cancel-then-register test",
     "evidence": "no test covers re-registration"}]})
EVIDENCE_READY = reply("READY", {"recommendation": "READY", "missing_evidence": [],
                                 "open_risks": []})
EVIDENCE_NOT_READY = reply("NOT_READY", {"recommendation": "NOT_READY",
                                         "missing_evidence": ["07-junit.xml"],
                                         "open_risks": ["no junit evidence"]})
SECURITY_CHANGES = reply("CHANGES", {"findings": [
    {"id": "SEC-01", "severity": "MEDIUM", "file": "campusflow/service.py", "line": 40,
     "category": "data_exposure", "description": "user id echoed in error text",
     "evidence": "service.py:40"}],
    "scanners": {"semgrep_high": 0, "pip_audit_high": 0, "secrets": 0}})
