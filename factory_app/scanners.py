"""Deterministic security scanners. Fixed argv, no shell, JSON evidence under runs/<CR>/.

  semgrep        Docker image (the only way it runs on the Windows dev machine)
  pip-audit      dependency vulnerabilities of the installed environment
  detect-secrets secrets in the files the branch changed

A scanner that cannot run is recorded as TOOL_UNAVAILABLE -- never as a clean scan.
The orchestrator runs these BEFORE the Security agent, so the evidence does not depend
on an LLM deciding to call a tool.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from . import gitops

SEMGREP_IMAGE = "semgrep/semgrep:1.185.0"
SEMGREP_CONFIG = "p/python"
OK, FINDINGS, UNAVAILABLE = "OK", "FINDINGS", "TOOL_UNAVAILABLE"
OUTPUT_FILES = {"semgrep": "semgrep.json", "pip_audit": "pip-audit.json",
                "secrets": "secrets.json"}  # pragma: allowlist secret


def _run(argv: list[str], cwd: Path, timeout: int = 600) -> tuple[int, str, str]:
    """(exit code, stdout, stderr). 127 = tool missing, 124 = timeout."""
    try:
        done = subprocess.run(argv, cwd=cwd, text=True, capture_output=True,
                              timeout=timeout, check=False, encoding="utf-8",
                              errors="replace")
    except FileNotFoundError as exc:
        return 127, "", f"TOOL_UNAVAILABLE: {exc}"
    except subprocess.TimeoutExpired:
        return 124, "", f"TIMEOUT after {timeout}s"
    return done.returncode, done.stdout, done.stderr


def _parse(stdout: str) -> dict | None:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _unavailable(code: int, stderr: str) -> dict:
    return {"status": UNAVAILABLE, "exit_code": code, "error": stderr.strip()[-1500:]}


def run_semgrep(worktree: Path) -> dict:
    code, out, err = _run(["docker", "run", "--rm", "-v", f"{worktree.resolve()}:/src",
                           SEMGREP_IMAGE, "semgrep", "scan", "--config", SEMGREP_CONFIG,
                           "--json", "--metrics", "off", "/src/campusflow"], worktree)
    data = _parse(out)
    if code not in (0, 1) or data is None:  # semgrep: 0 ok, 1 findings with --error
        return _unavailable(code, err)
    results = data.get("results", [])
    findings = [{"rule": r.get("check_id"), "file": str(r.get("path", "")).removeprefix("/src/"),
                 "line": r.get("start", {}).get("line"),
                 "severity": r.get("extra", {}).get("severity"),
                 "message": r.get("extra", {}).get("message", "")[:300]} for r in results]
    return {"status": FINDINGS if findings else OK, "count": len(findings),
            "high": sum(f["severity"] == "ERROR" for f in findings),
            "findings": findings, "errors": len(data.get("errors", []))}


def run_pip_audit(worktree: Path) -> dict:
    code, out, err = _run([sys.executable, "-m", "pip_audit", "--format", "json",
                           "--progress-spinner", "off"], worktree)
    data = _parse(out)
    if code not in (0, 1) or data is None:  # pip-audit: 1 = vulnerabilities found
        return _unavailable(code, err)
    vulns = [{"package": d["name"], "version": d.get("version"), "id": v.get("id"),
              "fix_versions": v.get("fix_versions", [])}
             for d in data.get("dependencies", []) for v in d.get("vulns", [])]
    return {"status": FINDINGS if vulns else OK, "count": len(vulns), "high": len(vulns),
            "findings": vulns, "packages_audited": len(data.get("dependencies", []))}


def run_secrets(worktree: Path, files: list[str]) -> dict:
    files = [f for f in files if (worktree / f).is_file()]
    if not files:
        return {"status": OK, "count": 0, "high": 0, "findings": [], "files_scanned": 0}
    code, out, err = _run([sys.executable, "-m", "detect_secrets", "scan", *files], worktree)
    data = _parse(out)
    if code != 0 or data is None:
        return _unavailable(code, err)
    # Never copy the secret itself (detect-secrets only stores a hash anyway).
    found = [{"file": path, "line": s.get("line_number"), "type": s.get("type")}
             for path, items in data.get("results", {}).items() for s in items]
    return {"status": FINDINGS if found else OK, "count": len(found), "high": len(found),
            "findings": found, "files_scanned": len(files)}


def run_all(worktree: Path, base_sha: str, out_dir: Path) -> dict:
    """Run every scanner, write runs/<CR>/<scanner>.json, return a compact summary."""
    changed = gitops.changed_files(worktree, base_sha)
    results = {"semgrep": run_semgrep(worktree), "pip_audit": run_pip_audit(worktree),
               "secrets": run_secrets(worktree, changed)}
    summary = {}
    for name, result in results.items():
        (out_dir / OUTPUT_FILES[name]).write_text(json.dumps(result, indent=2),
                                                  encoding="utf-8")
        summary[name] = {"status": result["status"], "count": result.get("count", 0),
                         "high": result.get("high", 0)}
    return summary
