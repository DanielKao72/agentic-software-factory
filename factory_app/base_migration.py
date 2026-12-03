"""Human-operated base migration for a paused run, separate from agent Git tools."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from uuid import uuid4

from . import gitops, state
from .tools import _confined_path

if TYPE_CHECKING:
    from .orchestrator import Orchestrator

PENDING = ".base-migration.json"
SUPPORTED = {state.S.IMPLEMENTING, state.S.TEST_ANALYSIS, state.S.VERIFYING, state.S.VERIFY_FAILED}
INFRA_ROOTS = ("factory_app/", "scripts/", "tests/factory/", ".github/workflows/")
INFRA_FILES = {"docs/ARCHITECTURE.md", "docs/REPO_MAP.md"}
OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
DIFF = ("diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-renames")


class MigrationError(RuntimeError):
    """The operation cannot safely proceed."""


@contextmanager
def run_lock(run_dir: Path):
    """Single writer across CLI invocations. The OS releases the lock after a crash."""
    lock = _confined_path(run_dir.parent.resolve(), f".locks/{run_dir.name}.lock", writing=True)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise MigrationError("Another factory operation holds this run's lock.") from exc
        yield


def require_no_migration(run_dir: Path) -> None:
    if (run_dir / PENDING).exists():
        raise MigrationError("A base migration is pending. Run migrate-base --recover first.")


def _git(repo: Path, *args: str, env: dict | None = None) -> bytes:
    result = subprocess.run(
        ["git", "--no-optional-locks", "--literal-pathspecs", *args],
        cwd=repo, capture_output=True, timeout=120,
        check=False, env={**os.environ, **(env or {})},
    )
    if result.returncode:
        output = result.stderr or result.stdout
        raise MigrationError(
            f"Git {args[0]} failed: {output.decode('utf-8', errors='replace').strip()[:1600]}"
        )
    return result.stdout


def _text(repo: Path, *args: str, env: dict | None = None) -> str:
    return _git(repo, *args, env=env).decode("utf-8").strip()


def _paths(output: bytes) -> list[str]:
    return [name.decode("utf-8") for name in output.split(b"\0") if name]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode()


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(_json(data))
    state._replace_with_retry(tmp, path)


def _hash_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _pending(worktree: Path, tree: str) -> dict:
    untracked = {}
    for name in _paths(_git(worktree, "ls-files", "-z", "--others", "--exclude-standard")):
        path = _confined_path(worktree, name)
        if not path.is_file():
            raise MigrationError(f"Unsupported untracked item: {name}")
        untracked[name] = _hash_file(path)
    return {
        "staged": _sha(_git(worktree, *DIFF, "--cached", tree, "--")),
        "unstaged": _sha(_git(worktree, *DIFF, "--")),
        "untracked": untracked,
    }


def _overlap(first: list[str], second: list[str]) -> list[str]:
    # Case-insensitive check also protects repositories transferred to Windows.
    normalized = [name.casefold() for name in second]
    return [name for name in first if any(
        name.casefold() == other or name.casefold().startswith(other + "/")
        or other.startswith(name.casefold() + "/") for other in normalized
    )]


def _infrastructure_paths(repo: Path, old: str, target: str) -> list[str]:
    commits = _text(repo, "rev-list", f"{old}..{target}").splitlines()
    paths = set()
    for commit in commits:
        # Also inspect side-branch commits, including changes later reverted in the target.
        paths.update(_paths(_git(
            repo, "diff-tree", "--root", "-m", "--no-commit-id", "--name-only", "-r",
            "--no-renames", "-z", commit, "--",
        )))
    prohibited = sorted(p for p in paths if p not in INFRA_FILES and not p.startswith(INFRA_ROOTS))
    if prohibited:
        raise MigrationError(f"Target history changes paths outside infrastructure: {prohibited}")
    return _paths(_git(repo, "diff", "--name-only", "--no-renames", "-z", old, target, "--"))


def _preview(orch: Orchestrator, target: str) -> dict:
    run = _confined_path(orch.runs_dir.resolve(), orch.cr)
    require_no_migration(run)
    state_file = run / "factory-state.json"
    raw = state_file.read_bytes()
    st = json.loads(raw)
    old = st.get("base_commit") or ""
    if (st.get("change_id") != orch.cr or st.get("status") not in SUPPORTED
            or st.get("plan") != "APPROVED" or not OID.fullmatch(old)):
        raise MigrationError("Migration requires an approved run with a worktree, before review.")
    plan_hash = st.get("approved_plan_sha256")
    if not plan_hash or _hash_file(orch.run_dir / "03-implementation-plan.md") != plan_hash:
        raise MigrationError("The approved plan hash no longer matches.")
    branch = f"factory/{orch.cr}"
    worktree = orch.worktree.resolve()
    if st.get("branch") != branch or not gitops.is_registered_worktree(
        orch.repo_root, orch.worktree.absolute(), branch
    ):
        raise MigrationError("The run does not own this registered worktree and branch.")
    # An immutable OID removes ambiguity from moving branch names and Git options.
    if not OID.fullmatch(target):
        raise MigrationError("Pass the full, reviewed commit SHA as --to.")
    if _text(orch.repo_root, "rev-parse", "--verify", f"{target}^{{commit}}") != target:
        raise MigrationError("The target must be a commit.")
    if old == target or _text(orch.repo_root, "merge-base", old, target) != old:
        raise MigrationError("The target must descend from the current base and change it.")
    head = _text(worktree, "rev-parse", "HEAD")
    if _text(worktree, "merge-base", "--all", head, target) != old:
        raise MigrationError("The current base must be the common ancestor of worktree and target.")
    if _git(worktree, "ls-files", "--unmerged", "-z"):
        raise MigrationError("Resolve the existing unmerged index before migration.")
    if any(item[0] == "S" or item[0].islower()
           for item in _paths(_git(worktree, "ls-files", "-v", "-z"))):
        raise MigrationError("Migration requires an index without sparse or assumed-clean entries.")
    if any(
        Path(_text(worktree, "rev-parse", "--path-format=absolute", "--git-path", name)).exists()
        for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
                     "rebase-apply", "sequencer", "BISECT_START")
    ):
        raise MigrationError("Finish the active Git operation in the run worktree first.")

    infra = _infrastructure_paths(orch.repo_root, old, target)
    if not infra:
        raise MigrationError("The target introduces no infrastructure changes.")
    files = _paths(_git(worktree, "diff", "--name-only", "--no-renames", "-z", old, head, "--"))
    prefix = ("diff", "--name-only", "--no-renames", "-z")
    pending_files = _paths(_git(worktree, *prefix, "--cached", head, "--"))
    pending_files += _paths(_git(worktree, *prefix, "--"))
    pending = _pending(worktree, head)
    conflicts = _overlap(infra, files + pending_files + list(pending["untracked"]))
    for path in infra:
        item = _confined_path(worktree, path, writing=True)
        if item.exists() and not _git(worktree, "ls-tree", "-z", head, "--", path):
            conflicts.append(path)  # includes ignored files in the way of an addition
    if conflicts:
        raise MigrationError(f"Infrastructure overlaps run changes: {sorted(set(conflicts))}")
    # Reject links/submodules introduced by the destination, and directory/file transitions.
    for item in _paths(_git(worktree, "ls-tree", "-r", "-z", target, "--", *infra)):
        if not item.startswith(("100644 ", "100755 ")):
            raise MigrationError("Infrastructure paths must contain ordinary tracked files.")

    objects = _text(worktree, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    with TemporaryDirectory(prefix="factory-base-preview-") as directory:
        env = {"GIT_OBJECT_DIRECTORY": directory, "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects}
        tree = _text(worktree, "merge-tree", "--write-tree", head, target, env=env)
        if not OID.fullmatch(tree):
            raise MigrationError("Git did not produce a single conflict-free candidate tree.")
        product_diff = _git(worktree, *DIFF, old, head, "--")
        if product_diff != _git(worktree, *DIFF, target, tree, "--", env=env):
            raise MigrationError("Candidate changes the run diff relative to the new base.")
        _git(worktree, "read-tree", "-n", "-m", "-u", head, tree, env=env)

    preview = {
        "change_id": orch.cr, "branch": branch, "old_base": old, "new_base": target,
        "old_head": head, "candidate_tree": tree, "state_sha256": _sha(raw),
        "plan_sha256": plan_hash, "infrastructure_paths": infra, "run_paths": files,
        "pending_paths": sorted(set(pending_files) | pending["untracked"].keys()),
        "pending": pending, "run_diff_sha256": _sha(product_diff),
        "operations": ["archive original evidence", "create human-attributed two-parent commit",
                       "carry forward index and worktree changes", "checkpoint new base"],
    }
    preview["approval"] = _sha(_json(preview))
    return preview


def preview(orch: Orchestrator, target: str) -> dict:
    """Compute a plan using temporary Git objects and read-only checks."""
    return _preview(orch, target)


def _approval(by: str, reason: str) -> dict:
    name, _, role = by.partition("/")
    if not name.strip() or role.strip().casefold() != "tech lead" or not reason.strip():
        raise MigrationError("A named Tech Lead and explicit authorization reason are required.")
    return {"by": by.strip(), "name": name.strip(), "reason": reason.strip(), "at": state.now()}


def _archive(run: Path, destination: Path) -> dict[str, str]:
    destination.mkdir(parents=True)
    hashes = {}
    for root, dirs, files in os.walk(run):
        current = Path(root)
        if current == run:
            dirs[:] = [name for name in dirs if name != "migrations"]
        for name in (*dirs, *files):
            path = current / name
            rel = path.relative_to(run).as_posix()
            _confined_path(run, rel)
            if name in dirs:
                continue
            if not stat.S_ISREG(path.lstat().st_mode):
                raise MigrationError(f"Cannot archive nonregular evidence: {rel}")
            content = path.read_bytes()
            target = destination / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            hashes[rel] = _sha(content)
    return hashes


def _finish(run: Path, record: dict, outcome: str) -> dict:
    record = {**record, "outcome": outcome, "finished_at": state.now()}
    _write_json(run / "migrations" / record["id"] / "manifest.json", record)
    (run / PENDING).unlink()
    return record


def _recover(orch: Orchestrator, record: dict, authorization: dict | None = None) -> dict:
    worktree = orch.worktree.resolve()
    branch = f"factory/{orch.cr}"
    if (record["change_id"] != orch.cr or record["branch"] != branch
            or not re.fullmatch(r"[0-9a-f]{32}", record["id"])
            or any(not OID.fullmatch(record[key]) for key in
                   ("old_base", "new_base", "old_head", "new_head"))):
        raise MigrationError("Cannot recover: invalid transaction manifest.")
    if not gitops.is_registered_worktree(orch.repo_root, orch.worktree.absolute(), branch):
        raise MigrationError("Cannot recover: the run no longer owns its worktree.")
    old, candidate = record["old_head"], record["new_head"]
    ref = f"refs/factory-migrations/{orch.cr}/{record['id']}"
    if (_text(worktree, "rev-parse", f"{ref}/before") != old
            or _text(worktree, "rev-parse", f"{ref}/after") != candidate):
        raise MigrationError("Cannot recover: Git backup refs do not match the transaction.")
    actual = _text(worktree, "rev-parse", "HEAD")
    if actual not in (old, candidate):
        raise MigrationError("Cannot recover: the worktree branch moved outside the transaction.")
    raw = (orch.run_dir / "factory-state.json").read_bytes()
    current = json.loads(raw)
    committed = any(item["id"] == record["id"] for item in current.get("base_migrations", []))
    if authorization:
        record = {**record, "recovery": authorization}
    if committed:
        if actual != candidate or current["base_commit"] != record["new_base"]:
            raise MigrationError("Cannot finalize: checkpoint and Git no longer agree.")
        if _pending(worktree, candidate) != record["pending"]:
            raise MigrationError("Cannot finalize: inspect unexpected pending changes first.")
        state._update_index(orch.runs_dir, current)
        return _finish(orch.run_dir, record, "APPLIED")
    if _sha(raw) != record["state_sha256"]:
        raise MigrationError("Cannot roll back: run state changed outside the transaction.")
    if _pending(worktree, old) != record["pending"]:
        if _pending(worktree, candidate) != record["pending"]:
            raise MigrationError("Partial checkout or concurrent edits. Inspect the manifest and "
                                 "backup refs before any manual recovery.")
        _git(worktree, "read-tree", "-m", "-u", candidate, old)
    if actual == candidate:
        _git(worktree, "update-ref", f"refs/heads/{record['branch']}", old, candidate)
    if _pending(worktree, old) != record["pending"]:
        raise MigrationError("Rollback needs manual review: pending changes differ.")
    return _finish(orch.run_dir, record, "ROLLED_BACK")


def recover(orch: Orchestrator, *, by: str, reason: str) -> dict:
    authorization = _approval(by, reason)
    with run_lock(orch.run_dir):
        run = _confined_path(orch.runs_dir.resolve(), orch.cr)
        marker = _confined_path(run, PENDING, writing=True)
        record = json.loads(marker.read_bytes())
        _confined_path(run, f"migrations/{record['id']}/manifest.json", writing=True)
        return _recover(orch, record, authorization)


def apply(orch: Orchestrator, target: str, *, approval: str, by: str, reason: str) -> dict:
    authorization = _approval(by, reason)
    if not re.fullmatch(r"[0-9a-f]{64}", approval):
        raise MigrationError("Applying requires the approval digest from a reviewed dry-run.")
    with run_lock(orch.run_dir):
        plan = _preview(orch, target)
        if approval != plan["approval"]:
            raise MigrationError("The reviewed plan is stale. Run dry-run again.")
        run, worktree = orch.run_dir, orch.worktree.resolve()
        migration_id = uuid4().hex
        directory = _confined_path(run.resolve(), f"migrations/{migration_id}")
        ref = f"refs/factory-migrations/{orch.cr}/{migration_id}"
        tree = _text(worktree, "merge-tree", "--write-tree", plan["old_head"], target)
        if tree != plan["candidate_tree"]:
            raise MigrationError("Git candidate tree changed after preview.")
        message = (f"[{orch.cr}] Human-authorized factory base migration\n\n"
                   f"Authorized by: {authorization['by']}\nReason: {authorization['reason']}\n"
                   f"Approval: {approval}")
        candidate = _text(worktree, "commit-tree", tree, "-p", plan["old_head"],
                          "-p", target, "-m", message,
                          env={"GIT_AUTHOR_NAME": authorization["name"]})
        hashes = _archive(run, directory / "before")
        raw = (run / "factory-state.json").read_bytes()
        if hashes.get("factory-state.json") != plan["state_sha256"] or (
            _sha(raw) != plan["state_sha256"]
        ):
            raise MigrationError("State changed while preparing the migration.")
        record = {**plan, "id": migration_id, "authorization": authorization,
                  "new_head": candidate, "backup_ref": f"{ref}/before",
                  "candidate_ref": f"{ref}/after", "evidence_sha256": hashes,
                  "previous_verification": json.loads(raw)["verification"],
                  "outcome": "PREPARED"}
        _git(worktree, "update-ref", record["backup_ref"], plan["old_head"])
        _git(worktree, "update-ref", record["candidate_ref"], candidate)
        _write_json(directory / "manifest.json", record)
        _write_json(run / PENDING, record)
        try:
            if (_text(worktree, "symbolic-ref", "HEAD") != f"refs/heads/{plan['branch']}"
                    or _text(worktree, "rev-parse", "HEAD") != plan["old_head"]
                    or _pending(worktree, plan["old_head"]) != plan["pending"]):
                raise MigrationError("The run changed while the migration was being prepared.")
            _git(worktree, "read-tree", "-m", "-u", plan["old_head"], candidate)
            _git(worktree, "update-ref", f"refs/heads/{plan['branch']}",
                 candidate, plan["old_head"])
            if _pending(worktree, candidate) != plan["pending"]:
                raise MigrationError("Pending changes differ after the checkout.")
            before = json.loads(raw)
            after = copy.deepcopy(before)
            entry = {key: record[key] for key in (
                "id", "old_base", "new_base", "old_head", "new_head", "backup_ref",
                "authorization", "run_diff_sha256",
            )}
            entry["manifest"] = f"migrations/{migration_id}/manifest.json"
            after.setdefault("base_migrations", []).append(entry)
            after.setdefault("tests_before_base_commit", before["base_commit"])
            after["base_commit"] = target
            after["head_commit"] = candidate
            state.save(run, after)
            orch.state = after
            return _finish(run, record, "APPLIED")
        except (OSError, subprocess.SubprocessError, MigrationError) as exc:
            try:
                result = _recover(orch, record)
            except (OSError, subprocess.SubprocessError, MigrationError) as recovery_error:
                raise MigrationError(f"Migration interrupted: {exc}. Recovery required: "
                                     f"{recovery_error}") from recovery_error
            if result["outcome"] == "APPLIED":
                orch.state = state.load(run)
                return result
            raise MigrationError(f"Migration rolled back: {exc}") from exc
