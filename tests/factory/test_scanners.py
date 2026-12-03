"""Scanner parsing with a fake subprocess: a scanner that cannot run is never a clean scan."""

import json

import pytest

from factory_app import scanners
from factory_app.scanners import OK, UNAVAILABLE
from factory_app.scanners import run_all as real_run_all  # conftest patches the module attr
from factory_app.tools import LocalToolContext, run_security_scans

SEMGREP_OUT = {"results": [
    {"check_id": "python.lang.security.audit.eval", "path": "/src/campusflow/service.py",
     "start": {"line": 12}, "extra": {"severity": "ERROR", "message": "eval is dangerous"}},
    {"check_id": "python.style", "path": "/src/campusflow/api.py",
     "start": {"line": 3}, "extra": {"severity": "INFO", "message": "style"}}],
    "errors": []}
PIP_AUDIT_OUT = {"dependencies": [
    {"name": "fastapi", "version": "0.1", "vulns": [{"id": "PYSEC-1", "fix_versions": ["0.2"]}]},
    {"name": "pyyaml", "version": "6.0", "vulns": []}]}
FAKE_HASH = "abc123deadbeef"  # pragma: allowlist secret
SECRETS_OUT = {"results": {"campusflow/settings.py": [
    {"type": "Secret Keyword", "line_number": 4, "hashed_secret": FAKE_HASH}]}}


def fake_run(code: int, stdout: str = "", stderr: str = ""):
    calls = []

    def _run(argv, cwd, timeout=600):
        calls.append(argv)
        return code, stdout, stderr

    _run.calls = calls
    return _run


@pytest.mark.parametrize("scan", [
    lambda wt: scanners.run_semgrep(wt),
    lambda wt: scanners.run_pip_audit(wt),
    lambda wt: scanners.run_secrets(wt, ["x.py"]),
])
@pytest.mark.parametrize(("code", "stdout"), [(127, ""), (124, ""), (2, "not json"),
                                              (0, "[1, 2]")])
def test_scanner_that_cannot_run_is_unavailable_not_clean(monkeypatch, tmp_path, scan,
                                                          code, stdout):
    (tmp_path / "x.py").write_text("x = 1\n")
    monkeypatch.setattr(scanners, "_run", fake_run(code, stdout, "boom"))
    result = scan(tmp_path)
    assert result["status"] == UNAVAILABLE
    assert result["status"] != OK


def test_semgrep_findings_are_parsed(monkeypatch, tmp_path):
    run = fake_run(0, json.dumps(SEMGREP_OUT))
    monkeypatch.setattr(scanners, "_run", run)
    result = scanners.run_semgrep(tmp_path)
    assert (result["status"], result["count"], result["high"]) == ("FINDINGS", 2, 1)
    assert result["findings"][0]["file"] == "campusflow/service.py"
    assert run.calls[0][:3] == ["docker", "run", "--rm"]
    assert scanners.SEMGREP_IMAGE in run.calls[0]


def test_pip_audit_vulnerabilities_are_findings(monkeypatch, tmp_path):
    monkeypatch.setattr(scanners, "_run", fake_run(1, json.dumps(PIP_AUDIT_OUT)))
    result = scanners.run_pip_audit(tmp_path)
    assert (result["status"], result["count"], result["packages_audited"]) == ("FINDINGS", 1, 2)
    assert result["findings"][0]["id"] == "PYSEC-1"


def test_secrets_report_location_never_the_secret(monkeypatch, tmp_path):
    (tmp_path / "campusflow").mkdir()
    (tmp_path / "campusflow" / "settings.py").write_text("password = 'x'\n")
    monkeypatch.setattr(scanners, "_run", fake_run(0, json.dumps(SECRETS_OUT)))
    result = scanners.run_secrets(tmp_path, ["campusflow/settings.py", "deleted.py"])
    assert result["findings"] == [{"file": "campusflow/settings.py", "line": 4,
                                   "type": "Secret Keyword"}]
    assert FAKE_HASH not in json.dumps(result)


def test_secrets_without_changed_files_does_not_run(monkeypatch, tmp_path):
    run = fake_run(127)
    monkeypatch.setattr(scanners, "_run", run)
    assert scanners.run_secrets(tmp_path, ["gone.py"])["status"] == OK
    assert run.calls == []


def test_run_all_writes_the_files_the_security_contract_reads(monkeypatch, tmp_path):
    monkeypatch.setattr(scanners, "_run", fake_run(127, "", "docker: not found"))
    monkeypatch.setattr(scanners.gitops, "changed_files", lambda wt, base: [])
    summary = real_run_all(tmp_path, "0" * 40, tmp_path)
    assert summary["semgrep"]["status"] == UNAVAILABLE
    assert summary["secrets"]["status"] == OK  # nothing changed -> nothing to scan
    for name in ("semgrep.json", "pip-audit.json", "secrets.json"):
        assert json.loads((tmp_path / name).read_text())["status"]


def test_only_security_may_run_scans(tmp_path, git_repo):
    from factory_app.gitops import create_worktree

    worktree = git_repo / ".factory" / "worktrees" / "CR-003"
    create_worktree(git_repo, worktree, "factory/CR-003", "main")
    (tmp_path / "runs" / "CR-003").mkdir(parents=True)
    state = {"workspace": str(worktree), "repo_root": str(git_repo),
             "base_sha": "a" * 40, "change_id": "CR-003",
             "runs_dir": str(tmp_path / "runs")}
    for agent in ("CoderAgent", "ReviewerAgent", "TestAnalystAgent", "EvidenceAgent"):
        result = run_security_scans(tool_context=LocalToolContext(agent, dict(state)))
        assert result["error"].startswith("DENIED"), agent
    ok = run_security_scans(tool_context=LocalToolContext("SecurityAgent", dict(state)))
    assert ok["ok"] and ok["summary"]["semgrep"]["status"] == "OK"  # conftest fake
