"""Deterministic web/back-end framework detection.

Detection is purely rule-based: it inspects manifest files (``package.json``,
``requirements.txt``, ``pyproject.toml``) and well-known config files. No
network access or AI is required, which makes the detector fully offline and
trivially unit-testable.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..logging_config import get_logger

logger = get_logger(__name__)


# Ordered by specificity: meta-frameworks must be checked before the library
# they build upon (e.g. Next.js before React).
_DEPENDENCY_SIGNATURES: Tuple[Tuple[str, str], ...] = (
    ("next", "Next.js"),
    ("nuxt", "Nuxt"),
    ("nuxt3", "Nuxt"),
    ("@nuxt/kit", "Nuxt"),
    ("astro", "Astro"),
    ("@angular/core", "Angular"),
    ("svelte", "Svelte"),
    ("@sveltejs/kit", "Svelte"),
    ("vue", "Vue"),
    ("vite", "Vite"),
    ("react", "React"),
    ("express", "Express"),
)

_CONFIG_FILE_SIGNATURES: Tuple[Tuple[str, str], ...] = (
    ("next.config.js", "Next.js"),
    ("next.config.mjs", "Next.js"),
    ("next.config.ts", "Next.js"),
    ("nuxt.config.js", "Nuxt"),
    ("nuxt.config.ts", "Nuxt"),
    ("astro.config.mjs", "Astro"),
    ("astro.config.ts", "Astro"),
    ("angular.json", "Angular"),
    ("svelte.config.js", "Svelte"),
    ("vite.config.js", "Vite"),
    ("vite.config.ts", "Vite"),
    ("vue.config.js", "Vue"),
)

_PY_DEPENDENCY_SIGNATURES: Tuple[Tuple[str, str], ...] = (
    ("fastapi", "FastAPI"),
    ("django", "Django"),
    ("flask", "Flask"),
)


def _read_json(path: Path) -> Optional[Dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not parse JSON %s: %s", path, exc)
        return None


def _detect_from_package_json(repo: Path) -> Optional[str]:
    pkg = repo / "package.json"
    if not pkg.is_file():
        return None
    data = _read_json(pkg)
    if not data:
        return None
    deps: Dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            deps.update(section)
    for dep_name, framework in _DEPENDENCY_SIGNATURES:
        if dep_name in deps:
            logger.debug("Framework %s detected via dependency %s", framework, dep_name)
            return framework
    return None


def _detect_from_config_files(repo: Path) -> Optional[str]:
    for filename, framework in _CONFIG_FILE_SIGNATURES:
        if (repo / filename).is_file():
            logger.debug("Framework %s detected via config %s", framework, filename)
            return framework
    return None


def _detect_python_framework(repo: Path) -> Optional[str]:
    blobs: List[str] = []
    req = repo / "requirements.txt"
    if req.is_file():
        try:
            blobs.append(req.read_text(encoding="utf-8").lower())
        except OSError:
            pass
    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        try:
            blobs.append(pyproject.read_text(encoding="utf-8").lower())
        except OSError:
            pass
    combined = "\n".join(blobs)
    if not combined:
        return None
    for dep_name, framework in _PY_DEPENDENCY_SIGNATURES:
        if dep_name in combined:
            logger.debug("Python framework %s detected", framework)
            return framework
    return None


def detect_languages(repo: Path) -> List[str]:
    """Return a coarse list of primary languages present in the repo."""
    languages: List[str] = []
    if (repo / "package.json").is_file():
        languages.append("JavaScript/TypeScript")
    if (repo / "requirements.txt").is_file() or (repo / "pyproject.toml").is_file():
        languages.append("Python")
    if (repo / "go.mod").is_file():
        languages.append("Go")
    if (repo / "Cargo.toml").is_file():
        languages.append("Rust")
    return languages


def detect_package_managers(repo: Path) -> List[str]:
    """Return detected package managers from lockfiles."""
    managers: List[str] = []
    lockfiles = {
        "package-lock.json": "npm",
        "yarn.lock": "yarn",
        "pnpm-lock.yaml": "pnpm",
        "bun.lockb": "bun",
        "poetry.lock": "poetry",
        "Pipfile.lock": "pipenv",
    }
    for lockfile, manager in lockfiles.items():
        if (repo / lockfile).is_file():
            managers.append(manager)
    return managers


def detect_framework(repo_path: Path | str) -> str:
    """Detect the primary framework used by a repository.

    Detection precedence:

    1. JS dependency signatures (most specific, meta-frameworks first).
    2. JS config-file signatures.
    3. Python dependency signatures.

    Returns ``"Unknown"`` when nothing matches.
    """
    repo = Path(repo_path)
    if not repo.exists():
        logger.warning("Repository path does not exist: %s", repo)
        return "Unknown"

    for detector in (
        _detect_from_package_json,
        _detect_from_config_files,
        _detect_python_framework,
    ):
        result = detector(repo)
        if result:
            return result

    # Fall back to a generic label if it is clearly a JS project.
    if (repo / "package.json").is_file():
        return "JavaScript"
    return "Unknown"
