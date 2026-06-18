"""Passive frontend security exposure audit — defensive checks only."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity
from ..services.failure_recording import build_failure_recording

logger = get_logger(__name__)

_SECRET_PATTERNS: List[tuple[re.Pattern[str], str, Severity]] = [
    (re.compile(r"\b(sk_live|sk_test)_[a-zA-Z0-9]{10,}\b"), "Stripe secret key", Severity.CRITICAL),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key", Severity.CRITICAL),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), "Google API key", Severity.CRITICAL),
    (re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----"), "Private key", Severity.CRITICAL),
    (re.compile(r"\beyJ[a-zA-Z0-9_\-]+\.[a-zA-Z0-9_\-]+\.[a-zA-Z0-9_\-]+\b"), "JWT token", Severity.HIGH),
    (re.compile(r"\b(client_secret|api_secret)\s*[:=]\s*['\"][^'\"]{8,}"), "Client secret", Severity.CRITICAL),
]

_SENSITIVE_STORAGE_KEYS = re.compile(
    r"(token|jwt|password|secret|session|auth|otp|credential|apikey|api_key)",
    re.IGNORECASE,
)

_SECURITY_HEADERS = {
    "content-security-policy": ("Content-Security-Policy", Severity.MEDIUM),
    "x-frame-options": ("X-Frame-Options / frame-ancestors", Severity.MEDIUM),
    "x-content-type-options": ("X-Content-Type-Options", Severity.LOW),
    "referrer-policy": ("Referrer-Policy", Severity.LOW),
    "permissions-policy": ("Permissions-Policy", Severity.LOW),
    "strict-transport-security": ("Strict-Transport-Security", Severity.MEDIUM),
}

_SAFE_SENSITIVE_PATHS = (
    "/.env",
    "/.git/config",
    "/config.json",
    "/admin",
    "/debug",
    "/server-status",
    "/phpinfo.php",
)

STORAGE_PROBE_JS = r"""
() => {
  const redact = (v) => {
    if (!v || v.length < 4) return '***';
    return v.slice(0, 3) + '***REDACTED***';
  };
  const storage = { localStorage: [], sessionStorage: [], cookies: [] };
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k) storage.localStorage.push({ key: k, valuePreview: redact(localStorage.getItem(k) || '') });
    }
  } catch (e) {}
  try {
    for (let i = 0; i < sessionStorage.length; i++) {
      const k = sessionStorage.key(i);
      if (k) storage.sessionStorage.push({ key: k, valuePreview: redact(sessionStorage.getItem(k) || '') });
    }
  } catch (e) {}
  try {
    storage.cookies = document.cookie.split(';').map(c => c.trim().split('=')[0]).filter(Boolean);
  } catch (e) {}
  return storage;
}
"""


def run_security_audit(pages: List[PageCapture], seed_url: str) -> List[Finding]:
    """Passive security exposure checks across captured pages."""
    findings: List[Finding] = []
    checked_maps: Set[str] = set()
    checked_paths: Set[str] = set()

    for page in pages:
        if page.is_file_download:
            continue
        findings.extend(_scan_html_js_secrets(page))
        findings.extend(_check_mixed_content(page))
        findings.extend(_check_security_headers(page))
        findings.extend(_check_cors(page))

        if page.html:
            findings.extend(_detect_source_map_refs(page, checked_maps))

    findings.extend(_probe_sensitive_paths(seed_url, checked_paths))
    return findings


def build_security_summary(findings: List[Finding]) -> Dict[str, Any]:
    security = [f for f in findings if f.type == FindingType.SECURITY]
    return {
        "total_findings": len(security),
        "critical": sum(1 for f in security if f.severity == Severity.CRITICAL),
        "high": sum(1 for f in security if f.severity == Severity.HIGH),
        "categories": list({f.title for f in security}),
    }


def _scan_html_js_secrets(page: PageCapture) -> List[Finding]:
    findings: List[Finding] = []
    content = page.html or ""
    if not content:
        return findings
    for pattern, label, severity in _SECRET_PATTERNS:
        match = pattern.search(content)
        if match:
            findings.append(
                Finding(
                    type=FindingType.SECURITY,
                    severity=severity,
                    title=f"Possible exposed secret: {label}",
                    description=f"Pattern matching {label} found in page source (value redacted).",
                    recommendation=(
                        "Move secrets server-side. Use environment variables on the backend only. "
                        "Rotate any exposed key immediately."
                    ),
                    page_url=page.url,
                    evidence={"pattern": label, "match_redacted": _redact(match.group(0))},
                    qc_priority="P2",
                )
            )
    return findings


def _check_mixed_content(page: PageCapture) -> List[Finding]:
    if not page.url.startswith("https://"):
        return []
    findings: List[Finding] = []
    for req in page.network_requests:
        if req.url.startswith("http://") and req.resource_type in ("image", "stylesheet", "script", "font"):
            findings.append(
                Finding(
                    type=FindingType.SECURITY,
                    severity=Severity.MEDIUM,
                    title="Mixed content detected",
                    description=f"HTTP asset loaded on HTTPS page: {req.url}",
                    recommendation="Serve all assets over HTTPS.",
                    page_url=page.url,
                    evidence=req.to_dict(),
                    qc_priority="P2",
                )
            )
            if len(findings) >= 3:
                break
    return findings


def _check_security_headers(page: PageCapture) -> List[Finding]:
    findings: List[Finding] = []
    headers: Dict[str, str] = {}
    for req in page.network_requests:
        if req.resource_type == "document" and req.url == page.url:
            break
    # Headers captured via document response aren't in NetworkRequest today;
    # probe via HEAD on page URL as fallback.
    try:
        import httpx  # type: ignore

        with httpx.Client(follow_redirects=True, timeout=8.0) as client:
            resp = client.head(page.url)
            headers = {k.lower(): v for k, v in resp.headers.items()}
    except Exception:  # noqa: BLE001
        return findings

    for header_key, (label, severity) in _SECURITY_HEADERS.items():
        if header_key not in headers:
            findings.append(
                Finding(
                    type=FindingType.SECURITY,
                    severity=severity,
                    title=f"Missing security header: {label}",
                    description=f"Response for {page.url} does not include {label}.",
                    recommendation=f"Configure {label} on your web server or CDN.",
                    page_url=page.url,
                    evidence={"header": label, "security_category": "header"},
                    qc_priority="P2",
                )
            )
    return findings[:6]


def _check_cors(page: PageCapture) -> List[Finding]:
    findings: List[Finding] = []
    for req in page.network_requests:
        if req.resource_type not in ("xhr", "fetch"):
            continue
        # CORS header not in model — skip unless we add header capture later
        break
    return findings


def _detect_source_map_refs(page: PageCapture, checked: Set[str]) -> List[Finding]:
    findings: List[Finding] = []
    for match in re.finditer(r"//# sourceMappingURL=(\S+)", page.html or ""):
        map_url = urljoin(page.url, match.group(1))
        if map_url in checked:
            continue
        checked.add(map_url)
        if _head_exists(map_url):
            findings.append(
                Finding(
                    type=FindingType.SECURITY,
                    severity=Severity.MEDIUM,
                    title="Source maps exposed in production",
                    description=f"Source map reachable at {map_url}",
                    recommendation="Disable production sourcemaps or restrict access.",
                    page_url=page.url,
                    evidence={"source_map_url": map_url},
                    qc_priority="P2",
                )
            )
    return findings


def _probe_sensitive_paths(seed_url: str, checked: Set[str]) -> List[Finding]:
    findings: List[Finding] = []
    parsed = urlparse(seed_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    try:
        import httpx  # type: ignore
        import time

        with httpx.Client(follow_redirects=False, timeout=6.0) as client:
            for path in _SAFE_SENSITIVE_PATHS:
                if path in checked:
                    continue
                checked.add(path)
                url = base + path
                time.sleep(QC_CONFIG.rate_limit_ms / 1000.0)
                try:
                    resp = client.head(url)
                    if resp.status_code < 400:
                        sev = Severity.CRITICAL if ".env" in path else Severity.HIGH
                        findings.append(
                            Finding(
                                type=FindingType.SECURITY,
                                severity=sev,
                                title="Public sensitive file may be exposed",
                                description=f"{url} returned HTTP {resp.status_code}.",
                                recommendation="Remove or restrict access to sensitive files.",
                                page_url=seed_url,
                                evidence={"path": path, "status": resp.status_code},
                                qc_priority="P2",
                            )
                        )
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
    return findings


def audit_storage(page) -> List[Finding]:
    """Check localStorage/sessionStorage for sensitive keys (Playwright page)."""
    findings: List[Finding] = []
    try:
        data = page.evaluate(STORAGE_PROBE_JS) or {}
    except Exception:  # noqa: BLE001
        return findings
    for store_name in ("localStorage", "sessionStorage"):
        for item in data.get(store_name, []):
            key = item.get("key", "")
            if _SENSITIVE_STORAGE_KEYS.search(key):
                findings.append(
                    Finding(
                        type=FindingType.SECURITY,
                        severity=Severity.HIGH,
                        title="Sensitive data in browser storage",
                        description=f"{store_name} key '{key}' may contain sensitive data (value redacted).",
                        recommendation="Do not store tokens or credentials in browser storage.",
                        evidence={"store": store_name, "key": key, "value_preview": item.get("valuePreview")},
                        qc_priority="P2",
                    )
                )
    return findings


def _head_exists(url: str) -> bool:
    try:
        import httpx  # type: ignore

        with httpx.Client(follow_redirects=True, timeout=6.0) as client:
            return client.head(url).status_code < 400
    except Exception:  # noqa: BLE001
        return False


def _redact(value: str) -> str:
    if len(value) <= 8:
        return "***"
    return value[:4] + "***REDACTED***"
