import os
import shutil

import pytest

from factory_app import gitops
from factory_app.tools import LocalToolContext, list_repo_files, read_repo_file, write_file

TARGET = "campusflow/service.py"


@pytest.fixture
def active_worktree(git_repo):
    worktree = git_repo / ".factory" / "worktrees" / "CR-002"
    gitops.create_worktree(git_repo, worktree, "factory/CR-002", "main")
    return worktree, {"workspace": str(worktree), "change_id": "CR-002",
                      "repo_root": str(git_repo), "plan_files": [TARGET]}


def test_coder_writes_only_approved_paths_in_registered_worktree(active_worktree, git_repo):
    worktree, state = active_worktree
    original = (git_repo / TARGET).read_bytes()
    ctx = LocalToolContext("CoderAgent", state)
    assert write_file(TARGET, "# isolated\n", tool_context=ctx)["ok"]
    assert (worktree / TARGET).read_text() == "# isolated\n"
    assert not write_file("campusflow/api.py", "", tool_context=ctx)["ok"]
    assert not write_file("campusflow/../campusflow/service.py", "", tool_context=ctx)["ok"]
    assert (git_repo / TARGET).read_bytes() == original


def test_registered_sibling_and_lexical_traversal_are_refused(active_worktree, git_repo):
    worktree, state = active_worktree
    sibling = worktree.with_name("CR-003")
    gitops.create_worktree(git_repo, sibling, "factory/CR-003", "main")
    for invalid in (sibling, worktree / ".." / worktree.name, git_repo):
        updated = {**state, "workspace": str(invalid)}
        ctx = LocalToolContext("CoderAgent", updated)
        assert not write_file(TARGET, "", tool_context=ctx)["ok"]


def test_matching_directory_without_registration_is_refused(git_repo):
    fake = git_repo / ".factory" / "worktrees" / "CR-002"
    fake.mkdir(parents=True)
    ctx = LocalToolContext("CoderAgent", {
        "workspace": str(fake), "repo_root": str(git_repo), "change_id": "CR-002",
        "plan_files": [TARGET],
    })
    assert not write_file(TARGET, "", tool_context=ctx)["ok"]
    assert not (fake / TARGET).exists()


def test_linked_target_cannot_write_outside_worktree(active_worktree, tmp_path):
    worktree, state = active_worktree
    outside = tmp_path / "outside.py"
    outside.write_text("protected", encoding="utf-8")
    target = worktree / TARGET
    target.unlink()
    os.link(outside, target)
    assert not write_file(TARGET, "", tool_context=LocalToolContext("CoderAgent", state))["ok"]
    assert outside.read_text() == "protected"


def test_symlinked_directory_refuses_external_reads_and_writes(active_worktree, tmp_path):
    worktree, state = active_worktree
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("protected", encoding="utf-8")
    link = worktree / "tests" / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"directory symlinks unavailable: {exc}")
    rel = "tests/linked/secret.py"
    state["plan_files"] = [rel]
    ctx = LocalToolContext("CoderAgent", state)
    assert not write_file(rel, "", tool_context=ctx)["ok"]
    assert not read_repo_file(rel, tool_context=ctx)["ok"]
    assert rel not in list_repo_files("tests", tool_context=ctx)["files"]
    assert (outside / "secret.py").read_text() == "protected"


def test_cross_repo_worktree_is_refused(active_worktree, tmp_path):
    worktree, state = active_worktree
    fake_parent = tmp_path / "another" / ".factory" / "worktrees"
    fake_parent.mkdir(parents=True)
    fake = fake_parent / worktree.name
    fake.mkdir()
    ctx = LocalToolContext("CoderAgent", {**state, "workspace": str(fake)})
    assert not write_file(TARGET, "", tool_context=ctx)["ok"]


def test_registered_path_with_non_ascii_characters(git_repo, tmp_path):
    repo = tmp_path / "fábrica local"
    shutil.copytree(git_repo, repo)
    worktree = repo / ".factory" / "worktrees" / "CR-002"
    gitops.create_worktree(repo, worktree, "factory/CR-002", "main")
    assert gitops.is_registered_worktree(repo, worktree.resolve(), "factory/CR-002")
