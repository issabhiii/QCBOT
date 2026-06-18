"""Discover and verify deployed website URLs for GitHub mode runtime QA."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from ..logging_config import get_logger
from .event_bus import emit_scan_event

logger = get_logger(__name__)

_MANIFEST_FILENAME = "qa-agent.json"
_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})
_GITHUB_PAGES_MISSING = (
    "there isn't a github pages site here",
    "404 - file not found",
    "site not found · github pages",
)
_GITHUB_REPO_UI_MARKERS = (
    "sign in to github",
    "github repository",
    "clone or download",
    "pull requests",
    "watching",
    "fork",
)


@dataclass
class DeployCandidate:
    """A candidate deployment URL and how it was discovered."""

    url: str
    method: str
    priority: int
    is_localhost: bool = False

    def normalized_url(self) -> str:
        url = self.url.strip()
        if not url.endswith("/"):
            url += "/"
        return url


@dataclass
class CandidateCheck:
    """Result of verifying a single deployment candidate."""

    url: str
    method: str
    verified: bool
    status: str  # ok | rejected | skipped_localhost
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "method": self.method,
            "verified": self.verified,
            "status": self.status,
            "reason": self.reason,
        }


@dataclass
class DeploymentDiscovery:
    """Aggregate deployment discovery outcome for reports."""

    manifest_found: bool = False
    candidates_checked: List[Dict[str, Any]] = field(default_factory=list)
    selected_url: Optional[str] = None
    method: Optional[str] = None
    verification_status: Optional[str] = None
    runtime_scan_enabled: bool = False
    message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "manifest_found": self.manifest_found,
            "candidates_checked": self.candidates_checked,
            "selected_url": self.selected_url,
            "method": self.method,
            "verification_status": self.verification_status,
            "runtime_scan_enabled": self.runtime_scan_enabled,
            "message": self.message,
        }


def parse_github_owner_repo(repo_url: str) -> Optional[Tuple[str, str]]:
    """Extract (owner, repo) from a GitHub repository URL."""
    url = repo_url.strip()
    if url.endswith(".git"):
        url = url[:-4]
    parsed = urlparse(url if "://" in url else f"https://{url}")
    path = parsed.path.strip("/")
    if not path:
        return None
    parts = path.split("/")
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if owner.lower() in ("github.com", "www.github.com") and len(parts) >= 3:
        owner, repo = parts[1], parts[2]
    repo = repo.removesuffix(".git")
    if not owner or not repo:
        return None
    return owner, repo


def is_localhost_url(url: str) -> bool:
    try:
        host = urlparse(url).hostname or ""
    except Exception:  # noqa: BLE001
        return False
    return host.lower() in _LOCALHOST_HOSTS


def discover_candidates(repo_path: Path | str, repo_url: Optional[str] = None) -> Tuple[List[DeployCandidate], bool]:
    """Collect deployment URL candidates in priority order."""
    root = Path(repo_path)
    manifest_found = False
    candidates: List[DeployCandidate] = []
    seen: set[str] = set()

    def add(url: str, method: str, priority: int) -> None:
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            return
        key = url.rstrip("/").lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            DeployCandidate(
                url=url,
                method=method,
                priority=priority,
                is_localhost=is_localhost_url(url),
            )
        )

    # A. qa-agent.json
    manifest = root / _MANIFEST_FILENAME
    if manifest.is_file():
        manifest_found = True
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            deployment_url = (data.get("deployment_url") or "").strip()
            if deployment_url:
                add(deployment_url, "qa-agent.json", 1)
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("Failed to read %s: %s", _MANIFEST_FILENAME, exc)

    # B. package.json homepage
    pkg = root / "package.json"
    if pkg.is_file():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
            homepage = (data.get("homepage") or "").strip()
            if homepage.startswith(("http://", "https://")):
                add(homepage, "package.json:homepage", 2)
        except (OSError, json.JSONDecodeError):
            pass

    # C. CNAME (GitHub Pages custom domain)
    cname = root / "CNAME"
    if cname.is_file():
        try:
            domain = cname.read_text(encoding="utf-8").strip().splitlines()[0].strip()
            if domain and "." in domain and " " not in domain:
                add(f"https://{domain.lstrip('.')}", "CNAME", 3)
        except OSError:
            pass

    # D. GitHub Pages inferred URL
    if repo_url:
        owner_repo = parse_github_owner_repo(repo_url)
        if owner_repo:
            owner, repo = owner_repo
            add(f"https://{owner}.github.io/{repo}/", "github_pages_inferred", 4)

    # E. Vercel / Netlify heuristics
    for url, method in _discover_platform_urls(root):
        add(url, method, 5)

    allow_localhost = _allow_localhost_deployment()
    non_local = [c for c in candidates if not c.is_localhost]
    local = [c for c in candidates if c.is_localhost]
    ordered = sorted(non_local, key=lambda c: c.priority)
    ordered.extend(sorted(local, key=lambda c: c.priority))
    if not allow_localhost:
        # Keep localhost candidates last so they are reported as skipped, not selected.
        pass
    return ordered, manifest_found


def discover_deployment(repo_path: Path | str, repo_url: Optional[str] = None) -> DeploymentDiscovery:
    """Discover, verify, and select a deployment URL for runtime QA."""
    result = DeploymentDiscovery()
    emit_scan_event("deployment_discovery_started", "Discovering deployed website URL", {"repo_url": repo_url})

    candidates, manifest_found = discover_candidates(repo_path, repo_url)
    result.manifest_found = manifest_found

    if not candidates:
        result.message = "No deployed website URL found. Static analysis only."
        result.verification_status = "no_candidates"
        emit_scan_event(
            "deployment_discovery_failed",
            result.message,
            result.to_dict(),
        )
        return result

    for candidate in candidates:
        emit_scan_event(
            "deployment_candidate_found",
            f"Candidate: {candidate.url} ({candidate.method})",
            {"url": candidate.url, "method": candidate.method},
        )

        if candidate.is_localhost and not _allow_localhost_deployment():
            check = CandidateCheck(
                url=candidate.url,
                method=candidate.method,
                verified=False,
                status="skipped_localhost",
                reason="Localhost URLs require QA_ALLOW_LOCALHOST_DEPLOYMENT=true",
            )
            result.candidates_checked.append(check.to_dict())
            continue

        ok, reason = verify_deployment_url(candidate.normalized_url())
        check = CandidateCheck(
            url=candidate.normalized_url(),
            method=candidate.method,
            verified=ok,
            status="ok" if ok else "rejected",
            reason=reason,
        )
        result.candidates_checked.append(check.to_dict())

        if ok:
            emit_scan_event(
                "deployment_candidate_verified",
                f"Verified deployment URL: {candidate.url}",
                {"url": candidate.url, "method": candidate.method},
            )
            result.selected_url = candidate.normalized_url()
            result.method = candidate.method
            result.verification_status = "ok"
            result.runtime_scan_enabled = True
            result.message = f"Runtime QA enabled against {candidate.url}"
            emit_scan_event(
                "deployment_url_selected",
                f"Selected deployment URL: {candidate.url} ({candidate.method})",
                result.to_dict(),
            )
            return result

        emit_scan_event(
            "deployment_candidate_verified",
            f"Rejected {candidate.url}: {reason}",
            {"url": candidate.url, "method": candidate.method, "verified": False, "reason": reason},
        )

    result.message = "No deployed website URL found. Static analysis only."
    result.verification_status = "all_rejected"
    emit_scan_event("deployment_discovery_failed", result.message, result.to_dict())
    return result


def verify_deployment_url(url: str) -> Tuple[bool, Optional[str]]:
    """Verify that a URL serves a real deployed HTML page."""
    try:
        import httpx  # type: ignore
    except Exception:  # pragma: no cover
        return False, "httpx unavailable"

    timeout = float(os.getenv("QA_DEPLOY_PROBE_TIMEOUT_SECONDS", "15"))
    headers = {"User-Agent": "QA-Agent/1.0 deployment-probe"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url, headers=headers)
    except httpx.TimeoutException:
        return False, "Request timed out"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)

    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}"

    content_type = resp.headers.get("content-type", "").lower()
    if "text/html" not in content_type and "application/xhtml" not in content_type:
        return False, f"Unexpected content-type: {content_type or 'unknown'}"

    body = resp.text[:50000].lower()
    for marker in _GITHUB_PAGES_MISSING:
        if marker in body:
            return False, "GitHub Pages site not found"

    if _looks_like_github_repo_ui(body, url):
        return False, "Page appears to be GitHub repository UI, not a deployed site"

    if len(body.strip()) < 50:
        return False, "Response body too small to be a valid page"

    return True, None


def _looks_like_github_repo_ui(body: str, url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if "github.com" in host:
        matches = sum(1 for m in _GITHUB_REPO_UI_MARKERS if m in body)
        return matches >= 2
    return False


def _discover_platform_urls(root: Path) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []

    netlify = root / "netlify.toml"
    if netlify.is_file():
        try:
            text = netlify.read_text(encoding="utf-8")
            match = re.search(r'url\s*=\s*["\'](https?://[^"\']+)["\']', text, re.IGNORECASE)
            if match:
                found.append((match.group(1), "netlify.toml"))
        except OSError:
            pass

    vercel = root / "vercel.json"
    if vercel.is_file():
        try:
            data = json.loads(vercel.read_text(encoding="utf-8"))
            for value in _walk_strings(data):
                if ".vercel.app" in value and value.startswith("http"):
                    found.append((value, "vercel.json"))
                    break
        except (OSError, json.JSONDecodeError):
            pass

    project = root / ".vercel" / "project.json"
    if project.is_file():
        try:
            data = json.loads(project.read_text(encoding="utf-8"))
            name = (data.get("name") or data.get("projectName") or "").strip()
            if name:
                found.append((f"https://{name}.vercel.app/", "vercel.project.json"))
        except (OSError, json.JSONDecodeError):
            pass

    return found


def _walk_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_strings(item)


def _allow_localhost_deployment() -> bool:
    return os.getenv("QA_ALLOW_LOCALHOST_DEPLOYMENT", "false").lower() in ("1", "true", "yes")


def detect_deploy_url(repo_path: Path | str, repo_url: Optional[str] = None) -> Optional[str]:
    """Backward-compatible helper: return first verified deployment URL."""
    result = discover_deployment(repo_path, repo_url)
    return result.selected_url if result.runtime_scan_enabled else None
