"""Mark source-checkout runs so a test build never reports a release version.

A run from a git checkout (``./aiuse-test.sh``, an editable install) reports
``5.6.2+git.<short-sha>`` (``.dirty`` appended when tracked files carry
uncommitted changes) instead of the bare ``5.6.2`` that released wheels,
Homebrew and pipx installs report. The label is a PEP 440 local version.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_GIT_TIMEOUT_S = 1.0
_NAME_RE = re.compile(r'(?m)^name\s*=\s*"aiuse"\s*$')
_cache: dict[str, str] = {}


def find_source_root(package_file: str | Path) -> Path | None:
    """Return the checkout root above ``package_file``, or None for an install.

    A checkout has ``.git`` (a directory, or the file a worktree leaves) beside
    a ``pyproject.toml`` whose project name is ``aiuse``.
    """
    try:
        start = Path(package_file).resolve().parent
    except (OSError, RuntimeError):
        return None
    for candidate in (start, *start.parents):
        if not (candidate / ".git").exists():
            continue
        try:
            text = (candidate / "pyproject.toml").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        return candidate if _NAME_RE.search(text) else None
    return None


def _git(root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def git_label(root: Path) -> str:
    """``git.<sha>`` or ``git.<sha>.dirty``; ``git.unknown`` on any failure."""
    sha = (_git(root, "rev-parse", "--short", "HEAD") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{4,40}", sha):
        return "git.unknown"
    status = _git(root, "status", "--porcelain", "--untracked-files=no")
    if status is None:
        return "git.unknown"
    return f"git.{sha}.dirty" if status.strip() else f"git.{sha}"


def build_version(base: str, package_file: str | Path) -> str:
    """``base`` for an installed release, ``base+git...`` for a source checkout."""
    key = f"{base}|{package_file}"
    if key not in _cache:
        root = find_source_root(package_file)
        _cache[key] = base if root is None else f"{base}+{git_label(root)}"
    return _cache[key]


def is_test_build(version: str) -> bool:
    return "+git." in version


def release_part(version: str) -> str:
    """The version without any local label (``5.6.2+git.abc`` -> ``5.6.2``)."""
    return version.split("+", 1)[0]
