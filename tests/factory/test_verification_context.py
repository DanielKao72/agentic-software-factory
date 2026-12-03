from xml.etree import ElementTree as ET

from factory_app.orchestrator import Orchestrator
from factory_app.tools import MAX_REPORT_PAGE_CHARS, LocalToolContext, read_repo_file
from factory_app.verification_context import summarize


def _junit(path, cases):
    suite = ET.Element("testsuite")
    for name, outcome, message in cases:
        case = ET.SubElement(suite, "testcase", classname="tests.product.test_api", name=name)
        if outcome:
            ET.SubElement(case, outcome, message=message)
    ET.ElementTree(suite).write(path, encoding="utf-8")


def test_small_report_keeps_counts_cases_and_gate_status(tmp_path):
    junit = tmp_path / "07-junit.xml"
    _junit(junit, [
        ("test_ok", "", ""), ("test_failure", "failure", "ValueError: invalid title"),
        ("test_error", "error", "RuntimeError: setup"), ("known", "skipped", "xfail"),
    ])
    summary = summarize("## ruff: PASS\n1 failed, 1 passed, 1 xfailed, 1 error\nRESULT: FAIL",
                        junit, 2000)
    assert "passed=1, failed=1, errors=1, xfailed=1" in summary
    assert "tests/product/test_api.py::test_failure" in summary
    assert "ValueError: invalid title" in summary and "RuntimeError: setup" in summary
    assert "ruff: PASS" in summary and "RESULT: FAIL" in summary


def test_large_repeated_report_groups_identical_errors_and_preserves_other_causes(tmp_path):
    junit = tmp_path / "07-junit.xml"
    cases = [(f"test_case_{n}", "failure", f"ProgrammingError: thread id {n}")
             for n in range(150)]
    cases.append(("test_other", "failure", "AssertionError: unexpected status"))
    _junit(junit, cases)
    report = ("repeated stack\n" * 100_000) + "\n151 failed\nRESULT: FAIL\n"
    summary = summarize(report, junit, 1200)
    assert len(summary) <= 1200 and "Truncated:" in summary
    assert summary.count("ProgrammingError") == 1 and "(+149 with same cause)" in summary
    assert "test_other" in summary and "AssertionError: unexpected status" in summary
    assert "failed=151" in summary


def test_incomplete_and_inconsistent_evidence_uses_honest_text_fallback(tmp_path):
    junit = tmp_path / "07-junit.xml"
    junit.write_text("<broken", encoding="utf-8")
    report = "ERROR tests/example.py::test_setup - ValueError: missing data\n1 error\n"
    summary = summarize(report, junit, 512)
    assert "JUnit unavailable" in summary and "ValueError: missing data" in summary
    assert len(summary) <= 512
    _junit(junit, [("stale", "failure", "unrelated")])
    assert "unrelated" not in summarize(report, junit, 512)
    incomplete = summarize("TIMEOUT after 600s", tmp_path / "missing.xml", 512)
    assert "counts or per-test details available" in incomplete and "TIMEOUT" in incomplete


def test_only_coder_auto_context_is_reduced_and_original_remains_pageable(tmp_path, monkeypatch):
    run = tmp_path / "CR-002"
    run.mkdir()
    path = run / "07-verification.txt"
    original = "repeat\n" * 7000 + "RESULT: FAIL\n"
    path.write_text(original, encoding="utf-8")
    monkeypatch.setattr("factory_app.orchestrator.config.VERIFICATION_CONTEXT_CHARS", 1000)
    (run / "factory-state.json").write_text("{}", encoding="utf-8")
    orch = Orchestrator("CR-002", runs_dir=tmp_path)
    relative = "runs/CR-002/07-verification.txt"
    # This fixture has no checkpoint. Provide the minimum context data needed for substitution.
    orch.state = {"base_branch": "main"}
    for agent in ("coder", "reviewer"):
        provided, blocks = orch._context_for({"agent": agent, "context": [relative]})
        assert provided == [relative]
        assert (original in blocks[0]) == (agent == "reviewer")
    ctx = LocalToolContext("CoderAgent", {"run_files": [relative], "runs_dir": str(tmp_path)})
    first = read_repo_file(relative, tool_context=ctx)
    assert first["next_offset"] == MAX_REPORT_PAGE_CHARS
    second = read_repo_file(relative, offset=first["next_offset"], tool_context=ctx)
    assert second["content"].startswith(original[MAX_REPORT_PAGE_CHARS:2*MAX_REPORT_PAGE_CHARS])
    assert not read_repo_file(relative.replace("CR-002", "CR-003"), tool_context=ctx)["ok"]
    assert path.read_text(encoding="utf-8") == original


def test_long_incomplete_report_keeps_honest_diagnostics_inside_minimum_budget(tmp_path):
    report = "\n".join(f"E RuntimeError: runner problem {i}" for i in range(200))
    summary = summarize(report, tmp_path / "missing.xml", 512)
    assert len(summary) <= 512
    assert "RuntimeError: runner problem" in summary and "Truncated:" in summary
    assert "Pytest: unavailable" in summary
