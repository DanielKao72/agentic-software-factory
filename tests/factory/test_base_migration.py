import json
import subprocess

import pytest

from factory_app import base_migration, gates, gitops, state
from factory_app.orchestrator import Orchestrator
from scripts import factory

AUTH = {"by": "Daniel / Tech Lead", "reason": "Approved controller infrastructure"}
PRODUCT = "campusflow/service.py"
INFRA = "factory_app/controller.py"


def git(repo, *args):
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=repo, check=True, capture_output=True,
    ).stdout


def commit(repo, path, message):
    git(repo, "add", "--", path)
    git(repo, "commit", "-m", message)
    return gitops.head(repo)


@pytest.fixture
def existing(make_orch, git_repo):
    orch = make_orch("CR-002")
    orch.create_run()
    plan = orch.run_dir / "03-implementation-plan.md"
    plan.write_text("Approved plan", encoding="utf-8")
    base = gitops.create_worktree(git_repo, orch.worktree, "factory/CR-002", "main")
    with (orch.worktree / PRODUCT).open("a", encoding="utf-8") as fp:
        fp.write("\n# Coder change\n")
    coder = gitops.commit(orch.worktree, [PRODUCT], "Coder result", "coder")
    test = "tests/product/test_added_for_migration.py"
    (orch.worktree / test).write_text("def test_new():\n    assert True\n", encoding="utf-8")
    original_head = gitops.commit(orch.worktree, [test], "Analyst result", "test_analyst")
    orch.state.update(status="IMPLEMENTING", plan="APPROVED", requirements="APPROVED",
                      base_commit=base, head_commit=coder, implementation_attempts=3,
                      verify_attempts=1, plan_files=[PRODUCT], tests_before={"passed": 7},
                      approved_plan_sha256=base_migration._hash_file(plan),
                      verification={"status": "FAIL", "failed": 4},
                      decisions=[{"gate": "plan", "decision": "APPROVED", "by": AUTH["by"]}])
    orch.state["metrics"]["llm_calls"] = 54
    orch._save()
    (orch.run_dir / "07-verification.txt").write_text(
        f"base: {base}  head: {original_head}\nRESULT: FAIL\n", encoding="utf-8",
    )
    (orch.run_dir / "07-junit.xml").write_text("<testsuite/>", encoding="utf-8")
    (git_repo / INFRA).parent.mkdir(exist_ok=True)
    (git_repo / INFRA).write_text("# infrastructure update\n", encoding="utf-8")
    target = commit(git_repo, INFRA, "Authorized infrastructure")
    return orch, target, original_head


def test_dry_run_and_migration_preserve_commits_diff_and_evidence(existing):
    orch, target, old_head = existing
    original = state.load(orch.run_dir)
    artifacts = {p.name: p.read_bytes() for p in orch.run_dir.iterdir() if p.is_file()}
    index = git(orch.worktree, "rev-parse", "--path-format=absolute", "--git-path", "index")
    from pathlib import Path

    index_path = Path(index.decode().strip())
    index_before = index_path.read_bytes()
    object_count = git(orch.repo_root, "count-objects", "-v")
    refs_before = git(orch.repo_root, "show-ref")
    preview = base_migration.preview(orch, target)
    assert preview["infrastructure_paths"] == [INFRA]
    assert preview["old_head"] == old_head and preview["new_base"] == target
    assert index_path.read_bytes() == index_before
    assert git(orch.repo_root, "count-objects", "-v") == object_count
    assert git(orch.repo_root, "show-ref") == refs_before
    assert not (orch.run_dir / "migrations").exists()
    record = base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert record["outcome"] == "APPLIED"
    live = state.load(orch.run_dir)
    assert live["base_commit"] == target and live["head_commit"] == record["new_head"]
    assert live["tests_before_base_commit"] == original["base_commit"]
    for key in ("status", "plan", "approved_plan_sha256", "decisions", "metrics", "verification",
                "implementation_attempts", "verify_attempts", "tests_before"):
        assert live[key] == original[key]
    assert git(orch.worktree, "show", "-s", "--format=%P", "HEAD").decode().split() == [
        old_head, target,
    ]
    assert git(orch.worktree, "show", "-s", "--format=%an", "HEAD").strip() == b"Daniel"
    assert gitops.head(orch.repo_root, record["backup_ref"]) == old_head
    assert gitops.changed_files(orch.worktree, target) == [
        PRODUCT, "tests/product/test_added_for_migration.py",
    ]
    assert gates.check_integrity(orch.worktree, target, {}).ok
    assert not gates.check_integrity(orch.worktree, original["base_commit"], {}).ok
    archived = orch.run_dir / "migrations" / record["id"] / "before"
    for name, content in artifacts.items():
        assert (archived / name).read_bytes() == content
        if name != "factory-state.json":
            assert (orch.run_dir / name).read_bytes() == content
    assert not (orch.run_dir / base_migration.PENDING).exists()


def test_migration_carries_staged_unstaged_and_untracked_product_changes(existing):
    orch, target, _ = existing
    path = orch.worktree / PRODUCT
    with path.open("a", encoding="utf-8") as fp:
        fp.write("# staged\n")
    git(orch.worktree, "add", "--", PRODUCT)
    with path.open("a", encoding="utf-8") as fp:
        fp.write("# unstaged\n")
    note = orch.worktree / "tests/product/pending-notes.txt"
    note.write_bytes(b"untracked payload")
    before = git(orch.worktree, "status", "--porcelain", "-z")
    preview = base_migration.preview(orch, target)
    assert set(preview["pending_paths"]) == {PRODUCT, "tests/product/pending-notes.txt"}
    record = base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert git(orch.worktree, "status", "--porcelain", "-z") == before
    assert path.read_text(encoding="utf-8").endswith("# staged\n# unstaged\n")
    assert note.read_bytes() == b"untracked payload"
    assert base_migration._pending(orch.worktree, record["new_head"]) == preview["pending"]
    assert not gates.check_integrity(orch.worktree, target, {}).ok


def test_dry_run_refuses_conflicting_worktree_without_writes(existing):
    orch, target, old_head = existing
    path = orch.worktree / INFRA
    path.parent.mkdir()
    path.write_text("local work", encoding="utf-8")
    with pytest.raises(base_migration.MigrationError, match="overlaps"):
        base_migration.preview(orch, target)
    assert path.read_text() == "local work"
    assert gitops.head(orch.worktree) == old_head
    assert not (orch.run_dir / "migrations").exists()


def test_rejects_target_with_product_changes(existing):
    orch, _, _ = existing
    path = orch.repo_root / PRODUCT
    with path.open("a", encoding="utf-8") as fp:
        fp.write("# not infrastructure\n")
    target = commit(orch.repo_root, PRODUCT, "Product change")
    with pytest.raises(base_migration.MigrationError, match="outside infrastructure"):
        base_migration.preview(orch, target)


def test_stale_or_unauthorized_migration_is_refused(existing):
    orch, target, old_head = existing
    preview = base_migration.preview(orch, target)
    with pytest.raises(base_migration.MigrationError, match="Tech Lead"):
        base_migration.apply(orch, target, approval=preview["approval"],
                             by="Coder / Agent", reason="automatic")
    with (orch.worktree / PRODUCT).open("a", encoding="utf-8") as fp:
        fp.write("# new since dry run\n")
    with pytest.raises(base_migration.MigrationError, match="stale"):
        base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert gitops.head(orch.worktree) == old_head
    assert not (orch.run_dir / base_migration.PENDING).exists()


def test_failed_checkpoint_rolls_back_without_losing_changes(existing, monkeypatch):
    orch, target, old_head = existing
    with (orch.worktree / PRODUCT).open("a", encoding="utf-8") as fp:
        fp.write("# preserve me\n")
    preview = base_migration.preview(orch, target)
    raw = (orch.run_dir / "factory-state.json").read_bytes()

    def fail(*args):
        raise OSError("checkpoint failed")

    monkeypatch.setattr(state, "save", fail)
    with pytest.raises(base_migration.MigrationError, match="rolled back"):
        base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert gitops.head(orch.worktree) == old_head
    assert (orch.run_dir / "factory-state.json").read_bytes() == raw
    assert (orch.worktree / PRODUCT).read_text().endswith("# preserve me\n")
    assert not (orch.worktree / INFRA).exists()
    assert not (orch.run_dir / base_migration.PENDING).exists()


def test_recovers_after_interruption_and_blocks_resume_while_pending(existing, monkeypatch):
    orch, target, old_head = existing
    preview = base_migration.preview(orch, target)

    def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(state, "save", interrupted)
    with pytest.raises(KeyboardInterrupt):
        base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert (orch.run_dir / base_migration.PENDING).is_file()
    with pytest.raises(base_migration.MigrationError, match="pending"):
        orch.resume()
    receipt = base_migration.recover(orch, **AUTH)
    assert receipt["outcome"] == "ROLLED_BACK"
    assert gitops.head(orch.worktree) == old_head


def test_resumes_normal_orchestrator_on_migrated_base(existing, monkeypatch):
    orch, target, _ = existing
    from factory_app.orchestrator import ScriptedRunner
    from tests.factory.scripted_replies import EVIDENCE_READY, REVIEW_PASS, SECURITY_PASS, reply

    preview = base_migration.preview(orch, target)
    record = base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    checks = gates.GateResult(True, [
        gates.Check(name, True, "ok") for name in ("pytest", "ruff", "contract", "integrity")
    ], {"passed": 8})
    observed = []

    def verify(workspace, base, junit):
        observed.append(base)
        assert gates.check_integrity(workspace, base, {}).ok
        junit.write_text("<testsuite/>", encoding="utf-8")
        return checks

    def coder(ctx):
        from factory_app.tools import git_diff

        # Coder has no git_diff permission and still receives the updated base in its session.
        assert ctx.state["base_sha"] == target
        assert not git_diff(tool_context=ctx)["ok"]
        return reply("IMPLEMENTED", {"tasks_done": ["TASK-01"]})

    monkeypatch.setattr(gates, "verification_gate", verify)
    resume = Orchestrator(orch.cr, runner=ScriptedRunner({
        "coder": [coder], "test_analyst": [reply("NO_GAPS", {})],
        "reviewer": [REVIEW_PASS], "security": [SECURITY_PASS], "evidence": [EVIDENCE_READY],
    }), runs_dir=orch.runs_dir, repo_root=orch.repo_root)
    result = resume.resume()
    assert result["status"] == "WAITING_RELEASE_DECISION"
    assert result["implementation_attempts"] == 4 and observed == [target]
    assert result["verification"]["base_commit"] == target
    assert result["verification"]["head_commit"] == record["new_head"]
    assert (orch.run_dir / "07-verification.r1.txt").is_file()


def test_cli_dry_run_is_default_and_apply_requires_approval(existing, capsys):
    orch, target, old_head = existing
    args = ["migrate-base", orch.cr, "--to", target]
    assert factory.main(args) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["old_head"] == old_head
    assert not (orch.run_dir / "migrations").exists()
    assert factory.main([*args, "--apply", "--by", AUTH["by"], "--reason", AUTH["reason"]]) == 1
    assert "approval digest" in capsys.readouterr().err


def test_recovery_finalizes_if_interrupted_after_state_commit(existing, monkeypatch):
    orch, target, _ = existing
    preview = base_migration.preview(orch, target)
    real_save = state.save

    def interrupt_after_commit(*args):
        real_save(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(state, "save", interrupt_after_commit)
    with pytest.raises(KeyboardInterrupt):
        base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    record = base_migration.recover(orch, **AUTH)
    assert record["outcome"] == "APPLIED"
    assert state.load(orch.run_dir)["base_commit"] == target
    assert gitops.head(orch.worktree) == record["new_head"]
    assert not (orch.run_dir / base_migration.PENDING).exists()


def test_active_factory_operation_blocks_migration(existing):
    orch, target, old_head = existing
    preview = base_migration.preview(orch, target)
    with base_migration.run_lock(orch.run_dir):
        with pytest.raises(base_migration.MigrationError, match="holds this run"):
            base_migration.apply(orch, target, approval=preview["approval"], **AUTH)
    assert gitops.head(orch.worktree) == old_head
