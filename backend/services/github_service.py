"""GitHub / git repository cloning service.

Wraps GitPython to clone repositories into the ``temp_repos`` directory. Includes
host allow-listing to avoid being abused as an arbitrary fetch tool, shallow
cloning for speed, and cleanup helpers.

If GitPython (or a system ``git``) is unavailable, the service raises a clear
``GitNotAvailableError`` so callers can degrade gracefully.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from ..config import ALLOWED_GIT_HOSTS, TEMP_REPOS_DIR
from ..logging_config import get_logger

logger = get_logger(__name__)


class GitNotAvailableError(RuntimeError):
    """Raised when git/GitPython is not installed."""


class RepositoryCloneError(RuntimeError):
    """Raised when a clone fails or a URL is rejected."""


_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _import_git():
    try:
        import git  # type: ignore

        return git
    except Exception as exc:  # pragma: no cover - import guard
        raise GitNotAvailableError(
            "GitPython is not available. Install with `pip install GitPython` "
            "and ensure the `git` executable is on PATH."
        ) from exc


def normalize_repo_url(repo_url: str) -> str:
    """Normalise a repo URL, appending ``.git`` for known hosts when missing."""
    url = repo_url.strip()
    # Allow shorthand like ``github.com/user/repo`` or ``user/repo``.
    if not url.startswith(("http://", "https://", "git@")):
        if url.count("/") == 1 and " " not in url:
            url = f"https://github.com/{url}"
        else:
            url = f"https://{url}"
    return url


def _validate_host(url: str) -> None:
    if not ALLOWED_GIT_HOSTS:
        return  # Allow-list disabled.
    host = urlparse(url).netloc.lower()
    # Strip credentials if present (user@host).
    if "@" in host:
        host = host.split("@", 1)[1]
    host = host.split(":", 1)[0]
    if host and host not in ALLOWED_GIT_HOSTS:
        raise RepositoryCloneError(
            f"Host '{host}' is not in the allowed git hosts: {ALLOWED_GIT_HOSTS}"
        )


def _derive_dir_name(url: str) -> str:
    tail = url.rstrip("/").split("/")[-1]
    tail = tail[:-4] if tail.endswith(".git") else tail
    safe = _SAFE_NAME_RE.sub("-", tail).strip("-") or "repo"
    return safe


class GitHubService:
    """Service for cloning git repositories locally."""

    def __init__(self, base_dir: Path = TEMP_REPOS_DIR) -> None:
        self._base_dir = Path(base_dir)
        self._base_dir.mkdir(parents=True, exist_ok=True)

    def clone(self, repo_url: str, depth: int = 1) -> Path:
        """Clone ``repo_url`` shallowly and return the local path.

        Raises:
            GitNotAvailableError: git/GitPython missing.
            RepositoryCloneError: invalid host or clone failure.
        """
        git = _import_git()
        url = normalize_repo_url(repo_url)
        _validate_host(url)

        dest = self._unique_destination(_derive_dir_name(url))
        logger.info("Cloning %s -> %s (depth=%d)", url, dest, depth)
        try:
            git.Repo.clone_from(url, str(dest), depth=depth, multi_options=["--single-branch"])
        except Exception as exc:  # GitPython raises GitCommandError etc.
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            raise RepositoryCloneError(f"Failed to clone {url}: {exc}") from exc
        logger.info("Clone complete: %s", dest)
        return dest

    def _unique_destination(self, name: str) -> Path:
        candidate = self._base_dir / name
        counter = 1
        while candidate.exists():
            candidate = self._base_dir / f"{name}-{counter}"
            counter += 1
        return candidate

    @staticmethod
    def cleanup(path: Path | str) -> None:
        """Remove a previously cloned repository directory."""
        target = Path(path)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
            logger.info("Removed cloned repo at %s", target)

    @staticmethod
    def is_available() -> bool:
        """Return ``True`` if git/GitPython can be used."""
        try:
            _import_git()
            return True
        except GitNotAvailableError:
            return False
