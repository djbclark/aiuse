"""Source-checkout runs report ``X.Y.Z+git.<sha>[.dirty]``; installs stay ``X.Y.Z``."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aiuse import buildinfo


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    buildinfo._cache.clear()


def _checkout(tmp_path: Path, name: str = "aiuse") -> Path:
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "{name}"\nversion = "1.0.0"\n', encoding="utf-8")
    pkg = tmp_path / "src" / "aiuse"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    return pkg / "__init__.py"


def _fake_git(monkeypatch: pytest.MonkeyPatch, sha: str = "7a32b46", status: str = "", rc: int = 0) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        assert kw.get("timeout") and "shell" not in kw
        out = sha + "\n" if "rev-parse" in argv else status
        return subprocess.CompletedProcess(argv, rc, out, "")

    monkeypatch.setattr(buildinfo.subprocess, "run", run)
    return calls


def test_checkout_gets_git_sha(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_git(monkeypatch)
    assert buildinfo.build_version("5.6.2", _checkout(tmp_path)) == "5.6.2+git.7a32b46"
    assert calls[0][:3] == ["git", "-C", str(tmp_path.resolve())]
    assert ["status", "--porcelain", "--untracked-files=no"] == calls[1][3:]


def test_dirty_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_git(monkeypatch, status=" M src/aiuse/cli.py\n")
    assert buildinfo.build_version("5.6.2", _checkout(tmp_path)) == "5.6.2+git.7a32b46.dirty"


def test_git_failure_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_git(monkeypatch, rc=128)
    assert buildinfo.build_version("5.6.2", _checkout(tmp_path)) == "5.6.2+git.unknown"


def test_git_missing_or_timeout_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(argv: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(buildinfo.subprocess, "run", boom)
    assert buildinfo.build_version("5.6.2", _checkout(tmp_path)) == "5.6.2+git.unknown"


def test_worktree_git_file_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    init = _checkout(tmp_path)
    (tmp_path / ".git").rmdir()
    (tmp_path / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    _fake_git(monkeypatch)
    assert buildinfo.build_version("5.6.2", init) == "5.6.2+git.7a32b46"


def test_installed_package_stays_plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_git(monkeypatch)
    site = tmp_path / "lib" / "site-packages" / "aiuse"
    site.mkdir(parents=True)
    assert buildinfo.build_version("5.6.2", site / "__init__.py") == "5.6.2"
    assert calls == []


def test_other_project_checkout_is_not_ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_git(monkeypatch)
    assert buildinfo.build_version("5.6.2", _checkout(tmp_path, name="other")) == "5.6.2"
    assert calls == []


def test_cached_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_git(monkeypatch)
    init = _checkout(tmp_path)
    buildinfo.build_version("5.6.2", init)
    buildinfo.build_version("5.6.2", init)
    assert len(calls) == 2


def test_helpers() -> None:
    assert buildinfo.release_part("5.6.2+git.abc.dirty") == "5.6.2"
    assert buildinfo.release_part("5.6.2") == "5.6.2"
    assert buildinfo.is_test_build("5.6.2+git.abc")
    assert not buildinfo.is_test_build("5.6.2")
