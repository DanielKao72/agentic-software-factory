"""Shared fixtures: an isolated runs/ dir, a throwaway git repo holding a copy of
CampusFlow, and a ScriptedRunner (no LLM). Tests never touch the real repository."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from factory_app.orchestrator import Orchestrator, ScriptedRunner
from factory_app.scanners import OUTPUT_FILES

ROOT = Path(__file__).resolve().parents[2]
REPO_COPY = ["docs", "AGENTS.md", ".gitignore", "pyproject.toml"]
# Frozen starter CampusFlow (campusflow/ + tests/product/). Factory tests script edits on
# exact product lines, so they must not depend on what a CR does to the live product.
# The ".txt" suffix keeps pytest, ruff and the integrity gate from treating it as code.
BASELINE_PRODUCT = Path(__file__).parent / "baseline_product"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory) -> Path:
    template = tmp_path_factory.mktemp("template") / "repo"
    for rel in REPO_COPY:
        src, dst = ROOT / rel, template / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    for src in BASELINE_PRODUCT.rglob("*.txt"):
        dst = (template / src.relative_to(BASELINE_PRODUCT)).with_suffix("")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return template


@pytest.fixture
def git_repo(tmp_path, repo_template) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(repo_template, repo)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "factory-test")
    _git(repo, "config", "user.email", "factory-test@example.invalid")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "baseline")
    return repo


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Factory tests are deterministic: any attempt to reach Gemini is a test bug."""
    def refuse(*_args, **_kwargs):
        raise AssertionError("factory tests must not call Gemini (use ScriptedRunner)")

    monkeypatch.setattr("factory_app.orchestrator.GeminiRunner.run", refuse)


_PYTEST_CACHE: dict[str, tuple] = {}


@pytest.fixture(autouse=True)
def cached_nested_pytest(monkeypatch):
    """Flow tests run the REAL pytest inside the run's worktree (baseline + gate), ~4 s
    each on Windows. Identical committed trees give identical results, so the first run
    of each tree is real and later ones reuse it (junit included). Dirty trees always run."""
    from factory_app import gates

    real = gates.run_pytest

    def run_pytest(workspace, junit):
        tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=workspace, text=True,
                              capture_output=True, check=False).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                               cwd=workspace, text=True, capture_output=True,
                               check=False).stdout.strip()
        if not tree or dirty:
            return real(workspace, junit)
        if tree not in _PYTEST_CACHE:
            result = real(workspace, junit)
            if not result[1]:  # no counts (timeout/crash): never cache a non-result
                return result
            data = Path(junit).read_bytes() if Path(junit).exists() else None
            _PYTEST_CACHE[tree] = (result, data)
        (check, counts, outcomes), data = _PYTEST_CACHE[tree]
        if data is not None:
            Path(junit).write_bytes(data)
        return check, dict(counts), dict(outcomes)

    monkeypatch.setattr(gates, "run_pytest", run_pytest)


@pytest.fixture(autouse=True)
def fake_scanners(monkeypatch):
    """No Docker or network in pytest: scanners report a clean, AVAILABLE scan.
    tests/factory/test_scanners.py exercises the real parsing with a fake subprocess."""
    def run_all(worktree, base_sha, out_dir):
        for name in OUTPUT_FILES.values():
            (out_dir / name).write_text(json.dumps({"status": "OK", "findings": []}),
                                        encoding="utf-8")
        return {name: {"status": "OK", "count": 0, "high": 0} for name in OUTPUT_FILES}

    monkeypatch.setattr("factory_app.scanners.run_all", run_all)


@pytest.fixture
def runs_dir(tmp_path, monkeypatch, git_repo):
    """Isolated runs/ and, for code that uses defaults (the CLI), a throwaway repo."""
    path = tmp_path / "runs"
    path.mkdir()
    monkeypatch.setattr("factory_app.orchestrator.RUNS_DIR", path)
    monkeypatch.setattr("factory_app.config.REPO_ROOT", git_repo)
    return path


@pytest.fixture
def make_orch(runs_dir, git_repo):
    def _make(cr: str, **replies) -> Orchestrator:
        return Orchestrator(cr, runner=ScriptedRunner(replies), runs_dir=runs_dir,
                            repo_root=git_repo)

    return _make
