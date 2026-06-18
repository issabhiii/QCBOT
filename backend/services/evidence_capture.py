"""Screenshot-based evidence packs for findings.

Each finding gets durable evidence (original + annotated screenshots, context)
so reports work offline without live website rendering.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import SCREENSHOTS_DIR
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, ViewportCapture
from .event_bus import emit_scan_event
from .finding_trace import get_trace

logger = get_logger(__name__)

_DEVICE_MAP = {"desktop": "desktop", "tablet": "iPad", "mobile": "iPhone14"}


def finding_evidence_dir(report_id: str) -> Path:
    path = Path(SCREENSHOTS_DIR) / report_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def attach_evidence_pack(
    findings: List[Finding],
    pages: List[PageCapture],
    report_id: str,
    *,
    emit_events: bool = False,
    browser: str = "chromium",
) -> None:
    """Attach screenshot evidence to each finding (mutates in place)."""
    page_index = _build_page_index(pages)
    evidence_dir = finding_evidence_dir(report_id)

    eligible = [
        f for f in findings if f.is_primary or f.occurrences <= 1
    ]
    total = len(eligible)

    for idx, finding in enumerate(eligible, start=1):
        try:
            _attach_one(
                finding,
                page_index,
                pages,
                report_id,
                evidence_dir,
                seq=idx,
                emit_events=emit_events,
                browser=browser,
                progress_index=idx,
                progress_total=total,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Evidence capture failed for %s: %s", finding.id, exc)


def _attach_one(
    finding: Finding,
    page_index: Dict[str, PageCapture],
    pages: List[PageCapture],
    report_id: str,
    evidence_dir: Path,
    *,
    seq: int,
    emit_events: bool,
    browser: str,
    progress_index: int = 0,
    progress_total: int = 0,
) -> None:
    ev = finding.evidence or {}
    if ev.get("skip_screenshot") or ev.get("dom_only") or ev.get("visibility_state") == "hidden":
        finding.evidence = {
            **ev,
            "evidence_mode": "dom_only",
            "selection_reason": "hidden/offscreen element — DOM evidence only, no page screenshot",
        }
        _log_evidence_mapping(
            finding,
            screenshot_path=None,
            crop_path=None,
            bbox=ev.get("bounding_box"),
            selection_reason="dom_only_hidden_element",
        )
        return

    existing_annotated = ev.get("annotated_screenshot_path")
    if existing_annotated and (Path(SCREENSHOTS_DIR) / existing_annotated).exists():
        finding.screenshot = existing_annotated
        return

    page = _find_page(page_index, finding.page_url)
    viewport_name = (
        finding.viewport
        or finding.evidence.get("screenshot_viewport")
        or (finding.affected_viewports[0] if finding.affected_viewports else None)
        or "desktop"
    )
    vp_capture = _find_viewport(page, viewport_name) if page else None
    if not vp_capture and page and page.viewports:
        vp_capture = page.viewports[0]

    source_file = _resolve_source_screenshot(finding, vp_capture, page_index)
    seq_label = f"{seq:03d}"
    original_name = f"finding_{seq_label}_{finding.id[:8]}_original.png"
    annotated_name = f"finding_{seq_label}_{finding.id[:8]}_annotated.png"
    original_rel = f"{report_id}/{original_name}"
    annotated_rel = f"{report_id}/{annotated_name}"

    bbox = (finding.evidence or {}).get("bounding_box") or {}
    crop_rel: Optional[str] = None

    if source_file:
        src_path = Path(SCREENSHOTS_DIR) / source_file
        if src_path.exists():
            if _valid_bbox(bbox):
                crop_name = f"finding_{seq_label}_{finding.id[:8]}_crop.png"
                crop_rel = f"{report_id}/{crop_name}"
                _crop_element(
                    src_path,
                    evidence_dir / crop_name,
                    bbox,
                    padding=max(20, min(int(bbox.get("width", 40)), int(bbox.get("height", 40))) // 4),
                )
                _annotate_screenshot(
                    evidence_dir / crop_name,
                    evidence_dir / annotated_name,
                    bbox,
                )
            else:
                shutil.copy2(src_path, evidence_dir / original_name)
                _annotate_screenshot(
                    evidence_dir / original_name,
                    evidence_dir / annotated_name,
                    None,
                )
            if emit_events:
                emit_scan_event(
                    "evidence_progress",
                    f"Evidence {progress_index}/{progress_total}: {finding.title}",
                    {
                        "finding_id": finding.id,
                        "annotated_screenshot_path": annotated_rel,
                        "screenshot_path": original_rel,
                        "page_url": finding.page_url,
                        "index": progress_index,
                        "total": progress_total,
                    },
                )
        else:
            original_rel = source_file
            annotated_rel = source_file
    elif finding.screenshot:
        original_rel = finding.screenshot
        annotated_rel = finding.screenshot
    else:
        return

    device = _DEVICE_MAP.get(viewport_name, viewport_name)
    reproduction = _build_reproduction_steps(finding)
    console_ctx = _build_console_context(page, finding)
    network_ctx = _build_network_context(page, finding)

    pack: Dict[str, Any] = {
        "finding_id": finding.id,
        "page_url": finding.page_url,
        "browser": browser,
        "device": device,
        "viewport": viewport_name,
        "screenshot_path": crop_rel or original_rel,
        "annotated_screenshot_path": annotated_rel,
        "bounding_box": bbox if _valid_bbox(bbox) else None,
        "crop_path": crop_rel,
        "evidence_caption": _build_evidence_caption(finding, bbox, viewport_name),
        "screenshot_page_url": page.url if page else finding.page_url,
        "screenshot_viewport": viewport_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "reproduction_steps": reproduction,
        "console_context": console_ctx,
        "network_context": network_ctx,
    }
    if finding.selector:
        pack["selector"] = finding.selector

    finding.evidence = {**(finding.evidence or {}), **pack}
    display_shot = crop_rel or annotated_rel
    finding.screenshot = display_shot
    finding.evidence["display_screenshot_path"] = display_shot
    finding.viewport = finding.viewport or viewport_name

    recording = dict(finding.failure_recording or {})
    recording.update(
        {
            "page_url": finding.page_url or recording.get("page_url"),
            "viewport": viewport_name,
            "browser": browser,
            "timestamp": pack["timestamp"],
            "steps": recording.get("steps") or reproduction,
            "reproduction_steps": reproduction,
            "screenshot_path": original_rel,
            "annotated_screenshot_path": annotated_rel,
            "console_context": console_ctx or recording.get("console_context", []),
            "network_context": network_ctx or recording.get("network_context", []),
        }
    )
    if recording.get("before_screenshot"):
        recording["before_screenshot_path"] = _normalize_screenshot_path(
            str(recording["before_screenshot"]), report_id
        )
    if recording.get("after_screenshot"):
        recording["after_screenshot_path"] = _normalize_screenshot_path(
            str(recording["after_screenshot"]), report_id
        )
    finding.failure_recording = recording

    selection_reason = "element_bbox_crop" if crop_rel else (
        "annotated_context_crop" if _valid_bbox(bbox) else "full_page_no_bbox"
    )
    _log_evidence_mapping(
        finding,
        screenshot_path=annotated_rel,
        crop_path=crop_rel,
        bbox=bbox if _valid_bbox(bbox) else None,
        selection_reason=selection_reason,
    )


def _build_evidence_caption(
    finding: Finding,
    bbox: Optional[Dict[str, Any]],
    viewport: str,
) -> str:
    parts = []
    if finding.selector:
        parts.append(f"Selector: {finding.selector}")
    parts.append(f"Viewport: {viewport}")
    if bbox and bbox.get("width") and bbox.get("height"):
        parts.append(f"Dimensions: {bbox['width']}×{bbox['height']}px")
    return " · ".join(parts)


def _log_evidence_mapping(
    finding: Finding,
    *,
    screenshot_path: Optional[str],
    crop_path: Optional[str],
    bbox: Optional[Dict[str, Any]],
    selection_reason: str,
) -> None:
    trace = get_trace()
    if not trace:
        return
    trace.log_evidence_mapping(
        finding,
        screenshot_path=screenshot_path,
        crop_path=crop_path,
        bbox=bbox,
        raw_in_group=finding.occurrences,
        suppressed_in_group=finding.suppressed_duplicates,
        selection_reason=selection_reason,
    )


def _crop_element(source: Path, dest: Path, bbox: Dict[str, Any], padding: int = 24) -> None:
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return
    try:
        img = Image.open(source).convert("RGB")
        x = max(0, int(bbox.get("x", 0)))
        y = max(0, int(bbox.get("y", 0)))
        w = int(bbox.get("width", 0))
        h = int(bbox.get("height", 0))
        if w <= 0 or h <= 0:
            return
        pad = max(padding, min(w, h) // 4)
        left = max(0, x - pad)
        top = max(0, y - pad)
        right = min(img.width, x + w + pad)
        bottom = min(img.height, y + h + pad)
        img.crop((left, top, right, bottom)).save(dest, format="PNG")
        _resize_image_max_height(dest, max_height=500)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Element crop failed: %s", exc)


def _resize_image_max_height(path: Path, max_height: int = 500) -> None:
    """Downscale evidence images so reports stay compact."""
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return
    try:
        img = Image.open(path).convert("RGB")
        if img.height <= max_height:
            return
        ratio = max_height / img.height
        new_size = (max(1, int(img.width * ratio)), max_height)
        img.resize(new_size, Image.Resampling.LANCZOS).save(path, format="PNG")
    except Exception as exc:  # noqa: BLE001
        logger.debug("Image resize failed: %s", exc)


def save_journey_screenshot(
    page,
    report_id: str,
    filename: str,
) -> Optional[str]:
    """Capture and persist a journey step screenshot; returns relative path."""
    evidence_dir = finding_evidence_dir(report_id)
    path = evidence_dir / filename
    try:
        page.screenshot(path=str(path), full_page=True)
        rel = f"{report_id}/{filename}"
        emit_scan_event(
            "screenshot_saved",
            f"Journey screenshot captured: {filename}",
            {"screenshot_path": rel},
        )
        return rel
    except Exception as exc:  # noqa: BLE001
        logger.debug("Journey screenshot failed: %s", exc)
        return None


def _annotate_screenshot(
    source: Path,
    dest: Path,
    bbox: Optional[Dict[str, Any]],
) -> None:
    try:
        from PIL import Image, ImageDraw  # type: ignore
    except ImportError:
        shutil.copy2(source, dest)
        return

    try:
        img = Image.open(source).convert("RGBA")
        if bbox:
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            x = int(bbox.get("x", 0))
            y = int(bbox.get("y", 0))
            w = int(bbox.get("width", 0))
            h = int(bbox.get("height", 0))
            if w > 0 and h > 0:
                draw.rectangle(
                    [x, y, x + w, y + h],
                    outline=(234, 179, 8, 255),
                    width=max(3, min(img.size) // 200),
                )
                draw.rectangle(
                    [x, y, x + w, y + h],
                    fill=(250, 204, 21, 40),
                )
            img = Image.alpha_composite(img, overlay)
        img.convert("RGB").save(dest, format="PNG")
        _resize_image_max_height(dest, max_height=500)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Annotation failed, copying original: %s", exc)
        shutil.copy2(source, dest)


def _build_reproduction_steps(finding: Finding) -> List[str]:
    steps: List[str] = []
    fr = finding.failure_recording or {}
    if fr.get("steps"):
        return list(fr["steps"])
    if fr.get("reproduction_steps"):
        return list(fr["reproduction_steps"])

    if finding.page_url:
        steps.append(f"Open {finding.page_url}")
    if finding.viewport:
        steps.append(f"Set viewport to {finding.viewport}")
    if finding.selector:
        steps.append(f"Locate element: {finding.selector}")

    type_steps = {
        FindingType.NETWORK: "Observe failed network request or broken asset in DevTools",
        FindingType.CONSOLE: "Open browser console and reproduce page load",
        FindingType.ACCESSIBILITY: "Run accessibility audit on the page",
        FindingType.RESPONSIVE: "Resize viewport or use device emulation to reproduce layout",
        FindingType.LAYOUT: "Scroll page and inspect layout at affected viewport",
        FindingType.FUNCTIONAL: "Attempt the user interaction described in the finding",
        FindingType.JOURNEY: "Follow the journey test steps",
        FindingType.SECURITY: "Inspect page source and console for exposed secrets",
        FindingType.CONTENT: "Review visible page copy for the flagged text",
    }
    extra = type_steps.get(finding.type)
    if extra:
        steps.append(extra)
    steps.append(f"Verify: {finding.title}")
    return steps


def _build_console_context(page: Optional[PageCapture], finding: Finding) -> List[Dict[str, Any]]:
    fr = finding.failure_recording or {}
    if fr.get("console_context"):
        return list(fr["console_context"])

    if not page:
        return []

    relevant: List[Dict[str, Any]] = []
    evidence_text = (finding.description or "").lower()
    for msg in page.console_messages:
        text = msg.text.lower()
        if finding.type == FindingType.CONSOLE:
            if msg.level in ("error", "warning") or "error" in evidence_text:
                relevant.append(msg.to_dict())
        elif msg.level == "error":
            relevant.append(msg.to_dict())
    return relevant[-10:]


def _build_network_context(page: Optional[PageCapture], finding: Finding) -> List[Dict[str, Any]]:
    fr = finding.failure_recording or {}
    if fr.get("network_context"):
        return list(fr["network_context"])

    if not page:
        return []

    evidence_url = (finding.evidence or {}).get("url", "")
    relevant: List[Dict[str, Any]] = []
    for req in page.network_requests:
        if evidence_url and evidence_url in req.url:
            relevant.append(req.to_dict())
        elif req.status and req.status >= 400:
            relevant.append(req.to_dict())
    return relevant[-15:]


def _resolve_source_screenshot(
    finding: Finding,
    vp_capture: Optional[ViewportCapture],
    page_index: Dict[str, PageCapture],
) -> Optional[str]:
    if vp_capture and vp_capture.screenshot:
        return vp_capture.screenshot
    if finding.screenshot:
        return finding.screenshot

    fr = finding.failure_recording or {}
    for key in ("after_screenshot_path", "before_screenshot_path", "annotated_screenshot_path"):
        if fr.get(key):
            return str(fr[key])

    page = _find_page(page_index, finding.page_url)
    if page:
        for vp in page.viewports:
            if vp.screenshot:
                return vp.screenshot
    return None


def _normalize_screenshot_path(name: str, report_id: str) -> str:
    if "/" in name:
        return name
    return f"{report_id}/{name}"


def _valid_bbox(bbox: Dict[str, Any]) -> bool:
    return bool(bbox.get("width") and bbox.get("height"))


def _build_page_index(pages: List[PageCapture]) -> Dict[str, PageCapture]:
    index: Dict[str, PageCapture] = {}
    for p in pages:
        index[p.url] = p
        index[p.url.rstrip("/") or p.url] = p
    return index


def _find_page(index: Dict[str, PageCapture], url: Optional[str]) -> Optional[PageCapture]:
    if not url:
        return None
    if url in index:
        return index[url]
    stripped = url.rstrip("/")
    return index.get(stripped)


def _find_viewport(page: Optional[PageCapture], viewport: Optional[str]) -> Optional[ViewportCapture]:
    if not page or not viewport:
        return None
    for vp in page.viewports:
        if vp.viewport == viewport:
            return vp
    return None
