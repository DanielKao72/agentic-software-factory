"""Bounded tools. Each one:

1. identifies the calling agent from ADK's injected `tool_context`,
2. checks factory_app/permissions.py (code, not prompt, enforces least privilege),
3. appends what it touched to session state `context_log` (-> runs/<CR>/context-log.json).

No tool accepts a shell string. No tool can merge or push.
"""

from __future__ import annotations

import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from . import gitops
from .config import REPO_ROOT
from .permissions import (
    ADK_NAMES,
    READ_ROOTS,
    PermissionDenied,
    check_read,
    check_write,
    normalize,
    require,
)
from .verification_context import REPORT_JUNIT, is_archived_report

MAX_READ_CHARS = 40_000
MAX_REPORT_PAGE_CHARS = 4_000
MAX_SEARCH_HITS = 50
BINARY_SUFFIXES = {".db", ".png", ".jpg", ".jpeg", ".zip", ".pdf", ".pyc", ".sqlite"}


# --- helpers -----------------------------------------------------------------

def _agent(tool_context: Any) -> str:
    """Contract name of the calling agent; 'intake'-level rights outside the factory."""
    name = getattr(tool_context, "agent_name", None)
    return ADK_NAMES.get(name, "intake")  # adk web / eval: read-only by default


def _state(tool_context: Any) -> dict:
    return tool_context.state if tool_context is not None else {}


def _confined_path(root: Path, relative: str, *, writing: bool = False) -> Path:
    """Reject links and Windows reparse points on every component below the trusted root."""
    path = root
    for part in Path(normalize(relative)).parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise PermissionDenied("links are not allowed in workspace or artifact paths")
        if writing and not stat.S_ISDIR(info.st_mode) and (
            not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
        ):
            raise PermissionDenied("writes require an ordinary, unlinked file")
    if not path.resolve().is_relative_to(root):
        raise PermissionDenied("path escapes its authorized root")
    return path


def _workspace(tool_context: Any) -> Path:
    """Accept only the registered factory branch for this orchestrator-provided run."""
    session = _state(tool_context)
    ws = session.get("workspace")
    if not ws:
        return REPO_ROOT.resolve()
    change = session.get("change_id", "")
    path = Path(ws)
    if not re.fullmatch(r"CR-\d{3}", change) or not path.is_absolute() or ".." in path.parts:
        raise PermissionDenied("workspace is not authorized for this run")
    root = Path(session.get("repo_root") or REPO_ROOT).resolve()
    try:
        expected = _confined_path(root, f".factory/worktrees/{change}")
        if path != expected or not gitops.is_registered_worktree(
            root, expected, f"factory/{change}"
        ):
            raise PermissionDenied("workspace is not the registered worktree for this run")
    except PermissionDenied:
        raise
    except (OSError, ValueError, gitops.GitError, subprocess.TimeoutExpired) as exc:
        raise PermissionDenied("could not verify the run's Git worktree") from exc
    return expected


class LocalToolContext:
    """Minimal stand-in for ADK's ToolContext (ScriptedRunner, tests)."""

    def __init__(self, agent_name: str, state: dict):
        self.agent_name = agent_name
        self.state = state


def _log(tool_context: Any, entry: dict) -> None:
    if tool_context is None:
        return
    state = tool_context.state
    # Reassign (not append) so ADK records the state delta.
    state["context_log"] = [*state.get("context_log", []), {"agent": _agent(tool_context), **entry}]


def _run_files(tool_context: Any) -> list[str]:  # runs/<CR>/... globs from the contract
    return list(_state(tool_context).get("run_files", []))


def _denied(tool_context: Any, tool: str, target: str, exc: Exception) -> dict:
    _log(tool_context, {"tool": tool, "target": target, "ok": False, "denied": str(exc)})
    return {"ok": False, "error": f"DENIED: {exc}"}


def _iter_files(root: Path, base: Path):
    for path in sorted(base.rglob("*")) if base.is_dir() else [base]:
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        try:
            _confined_path(root, rel.as_posix())
        except PermissionDenied:
            continue
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        yield path, rel.as_posix()


# --- read-only tools -------------------------------------------------------------

def _resolve(tool_context: Any, rel: str) -> Path:
    """runs/<CR>/... lives in the runs dir; everything else in the workspace."""
    if rel.startswith("runs/"):
        runs_dir = Path(_state(tool_context).get("runs_dir") or REPO_ROOT / "runs")
        return _confined_path(runs_dir.resolve(), rel.removeprefix("runs/"))
    return _confined_path(_workspace(tool_context), rel)


def _code_roots(path: str) -> list[str]:
    """Roots a list/search may walk. runs/ is never walked: run artifacts an agent
    may see are already in its context (and readable one by one via read_repo_file)."""
    base = normalize(path) if path.strip() else ""
    roots = [base] if base else [r for r in READ_ROOTS if r != "runs"]
    for root in roots:
        top = root.split("/", 1)[0]
        if top not in READ_ROOTS or top == "runs":
            raise PermissionDenied(f"listing/searching not allowed under {top!r}")
    return roots


def list_repo_files(prefix: str = "", tool_context: Any = None) -> dict:
    """List text files under docs/, change_requests/, campusflow/ or tests/."""
    try:
        require(_agent(tool_context), "read")
        ws = _workspace(tool_context)
        bases = [_confined_path(ws, root) for root in _code_roots(prefix)]
    except PermissionDenied as exc:
        return _denied(tool_context, "list_repo_files", prefix, exc)
    files = [rel for base in bases for _, rel in _iter_files(ws, base)]
    _log(tool_context, {"tool": "list_repo_files", "target": prefix or "*", "ok": True})
    return {"ok": True, "files": files[:250], "truncated": len(files) > 250}


def read_repo_file(relative_path: str, tool_context: Any = None, offset: int = 0) -> dict:
    """Read a page of an allowlisted UTF-8 file. Pass next_offset for the next page."""
    agent = _agent(tool_context)
    try:
        rel = check_read(agent, relative_path, _run_files(tool_context))
        path = _resolve(tool_context, rel)
        if not 0 <= offset <= 10_000_000:
            raise PermissionDenied("offset must be a nonnegative character offset up to 10000000")
    except PermissionDenied as exc:
        return _denied(tool_context, "read_repo_file", relative_path, exc)
    if not path.is_file():
        return {"ok": False, "error": "file does not exist"}
    if path.suffix.lower() in BINARY_SUFFIXES:
        return {"ok": False, "error": "binary file not supported"}
    small_page = rel.startswith("runs/") and (
        agent == "evidence" or path.name in REPORT_JUNIT or is_archived_report(path.name)
    )
    limit = MAX_REPORT_PAGE_CHARS if small_page else MAX_READ_CHARS
    with path.open(encoding="utf-8", errors="replace") as file:
        remaining = offset
        while remaining and (chunk := file.read(min(remaining, 8192))):
            remaining -= len(chunk)
        text = file.read(limit + 1)
    truncated = len(text) > limit
    entry = {"tool": "read_repo_file", "target": rel, "ok": True}
    if offset:
        entry["offset"] = offset
    _log(tool_context, entry)
    return {
        "ok": True,
        "path": rel,
        "content": text[:limit] + ("\n...[TRUNCATED]..." if truncated else ""),
        "next_offset": offset + limit if truncated else None,
    }


def search_repo(pattern: str, path: str = "", tool_context: Any = None) -> dict:
    """grep-like search (regex, or literal if the regex is invalid). Max 50 hits."""
    try:
        require(_agent(tool_context), "search")
        ws = _workspace(tool_context)
        bases = [_confined_path(ws, root) for root in _code_roots(path)]
    except PermissionDenied as exc:
        return _denied(tool_context, "search_repo", f"{pattern} @ {path}", exc)
    try:
        regex = re.compile(pattern)
    except re.error:
        regex = re.compile(re.escape(pattern))
    hits = []
    for base in bases:
        for file, rel in _iter_files(ws, base):
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            hits += [
                {"file": rel, "line": n, "text": line.strip()[:200]}
                for n, line in enumerate(lines, 1)
                if regex.search(line)
            ]
    _log(tool_context, {"tool": "search_repo", "target": f"{pattern} @ {path or '*'}", "ok": True})
    return {"ok": True, "hits": hits[:MAX_SEARCH_HITS], "capped": len(hits) > MAX_SEARCH_HITS}


# --- starter tools kept for compatibility (replaced by bounded versions in M2) ---

def run_baseline_verification() -> dict:
    """Run an allowlisted deterministic baseline. No arbitrary shell input."""
    import sys

    commands = [
        [sys.executable, "-m", "pytest", "-q"],
        [sys.executable, "-m", "ruff", "check", "campusflow", "tests", "factory_app", "scripts"],
    ]
    results, all_ok = [], True
    for command in commands:
        done = subprocess.run(
            command, cwd=REPO_ROOT, text=True, capture_output=True, timeout=300, check=False
        )
        all_ok = all_ok and done.returncode == 0
        results.append({"command": " ".join(command[1:]), "returncode": done.returncode,
                        "stdout": done.stdout[-6000:], "stderr": done.stderr[-3000:]})
    return {"ok": all_ok, "results": results}


EVIDENCE_FILES = {"14-evidence-summary.md"}


def write_run_evidence(filename: str, content: str, tool_context: Any = None) -> dict:
    """Evidence agent only: write its own narrative artifact under runs/<CR>/."""
    try:
        require(_agent(tool_context), "write_evidence")
        if filename not in EVIDENCE_FILES:
            raise PermissionDenied(f"evidence agent may only write {sorted(EVIDENCE_FILES)}")
        change_id = _state(tool_context).get("change_id", "")
        if not re.fullmatch(r"CR-\d{3}", change_id):
            raise PermissionDenied("no active change_id in session")
        runs_dir = Path(_state(tool_context).get("runs_dir") or REPO_ROOT / "runs").resolve()
        path = _confined_path(runs_dir, f"{change_id}/{filename}", writing=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        return _denied(tool_context, "write_run_evidence", filename, exc)
    _log(tool_context, {"tool": "write_run_evidence", "target": filename, "ok": True})
    return {"ok": True, "path": f"runs/{change_id}/{filename}"}


# --- bounded write / exec tools (Coder, Test Analyst) --------------------------------

MAX_WRITE_CHARS = 60_000


def _require_worktree(tool_context: Any) -> Path:
    if not _state(tool_context).get("workspace"):
        raise PermissionDenied("no factory worktree in this session; writes are disabled")
    return _workspace(tool_context)


def write_file(relative_path: str, content: str, tool_context: Any = None) -> dict:
    """Create/overwrite one file. Coder: only files in the approved plan (campusflow/,
    tests/). Test Analyst: tests/ only. Everything else is DENIED."""
    agent = _agent(tool_context)
    try:
        ws = _require_worktree(tool_context)
        rel = check_write(agent, relative_path, _state(tool_context).get("plan_files"))
        path = _confined_path(ws, rel, writing=True)
        if len(content) > MAX_WRITE_CHARS:
            raise PermissionDenied(f"content too large ({len(content)} chars)")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        return _denied(tool_context, "write_file", relative_path, exc)
    _log(tool_context, {"tool": "write_file", "target": rel, "ok": True})
    return {"ok": True, "path": rel, "chars": len(content)}


def run_verification(tool_context: Any = None) -> dict:
    """Run pytest + ruff in the run's worktree (fixed commands, no arguments).
    Informational only: the orchestrator's verification gate decides PASS/FAIL."""
    import sys

    try:
        require(_agent(tool_context), "exec_verify")
        ws = _require_worktree(tool_context)
    except PermissionDenied as exc:
        return _denied(tool_context, "run_verification", "", exc)
    results = {}
    for name, argv in (
        ("pytest", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]),
        ("ruff", [sys.executable, "-m", "ruff", "check", "campusflow", "tests"]),
    ):
        done = subprocess.run(argv, cwd=ws, text=True, capture_output=True, timeout=1800,
                              check=False)
        results[name] = {"returncode": done.returncode,
                         "output_tail": (done.stdout + done.stderr)[-4000:]}
    _log(tool_context, {"tool": "run_verification", "target": "pytest+ruff", "ok": True})
    return {"ok": True, "results": results,
            "note": "Informational. Only the deterministic verification gate decides PASS."}


def git_commit(message: str, tool_context: Any = None) -> dict:
    """Commit all current changes on factory/<CR>. Every changed path is re-checked
    against your write permissions; if any is not allowed, nothing is committed."""
    agent = _agent(tool_context)
    try:
        require(agent, "git_commit")
        ws = _require_worktree(tool_context)
        changed = gitops.dirty_files(ws)
        if not changed:
            raise PermissionDenied("nothing to commit")
        plan = _state(tool_context).get("plan_files")
        for path in changed:
            rel = check_write(agent, path, plan)
            _confined_path(ws, rel, writing=True)
        cr = _state(tool_context).get("change_id", "CR-???")
        sha = gitops.commit(ws, changed, f"[{cr}] {message.strip()[:200]}", agent)
    except (OSError, gitops.GitError) as exc:
        return _denied(tool_context, "git_commit", message[:80], exc)
    _log(tool_context, {"tool": "git_commit", "target": sha[:12], "ok": True})
    return {"ok": True, "commit": sha, "files": changed}


def git_diff(tool_context: Any = None) -> dict:
    """Diff of factory/<CR> against its base commit (read-only)."""
    try:
        require(_agent(tool_context), "git_diff")
        ws = _require_worktree(tool_context)
        base = _state(tool_context).get("base_sha", "")
        if not re.fullmatch(r"[0-9a-f]{40}", base):
            raise PermissionDenied("no base commit in session")
        text = gitops.diff(ws, base)
    except (PermissionDenied, gitops.GitError) as exc:
        return _denied(tool_context, "git_diff", "", exc)
    _log(tool_context, {"tool": "git_diff", "target": f"{base[:12]}...HEAD", "ok": True})
    return {"ok": True, "diff": text}


def run_security_scans(tool_context: Any = None) -> dict:
    """Security only: re-run Semgrep, pip-audit and detect-secrets on factory/<CR>
    (fixed commands). The orchestrator already ran them once; their JSON is in your context."""
    from . import scanners

    try:
        require(_agent(tool_context), "exec_scan")
        ws = _require_worktree(tool_context)
        base = _state(tool_context).get("base_sha", "")
        if not re.fullmatch(r"[0-9a-f]{40}", base):
            raise PermissionDenied("no base commit in session")
        change_id = _state(tool_context).get("change_id", "")
        if not re.fullmatch(r"CR-\d{3}", change_id):
            raise PermissionDenied("no active change_id in session")
        runs_dir = Path(_state(tool_context).get("runs_dir") or REPO_ROOT / "runs").resolve()
        out_dir = _confined_path(runs_dir, change_id)
        for filename in scanners.OUTPUT_FILES.values():
            _confined_path(out_dir, filename, writing=True)
    except OSError as exc:
        return _denied(tool_context, "run_security_scans", "", exc)
    summary = scanners.run_all(ws, base, out_dir)
    _log(tool_context, {"tool": "run_security_scans", "target": "semgrep+pip-audit+secrets",
                        "ok": True})
    return {"ok": True, "summary": summary}


# Contract `allow:` names -> callables. Tools for later milestones are added here.
TOOL_REGISTRY = {
    "read_repo_file": read_repo_file,
    "list_repo_files": list_repo_files,
    "search_repo": search_repo,
    "write_run_evidence": write_run_evidence,
    "write_file": write_file,
    "run_verification": run_verification,
    "git_commit": git_commit,
    "git_diff": git_diff,
    "run_security_scans": run_security_scans,
}
