"""Spatial suppression helpers for per-page duplicate finding control."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional

from .finding_trace import bbox_center_distance, get_trace


@dataclass(frozen=True)
class SuppressionRegion:
    x: float
    y: float
    width: float
    height: float

    @property
    def cx(self) -> float:
        return self.x + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.height / 2.0

    def as_dict(self) -> Dict[str, float]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}


class SpatialSuppressor:
    """Per-page suppression by type and spatial neighborhood."""

    def __init__(self, radius_px: int, max_per_type: int) -> None:
        self._radius_px = max(0, int(radius_px))
        self._max_per_type = max(1, int(max_per_type))
        self._regions: Dict[str, List[SuppressionRegion]] = defaultdict(list)
        self._counts: Dict[str, int] = defaultdict(int)
        self._parent_ids: Dict[str, List[str]] = defaultdict(list)

    def skip_reason(self, finding_type: str, bbox: Optional[Dict], finding_id: str = "") -> Optional[str]:
        if self._counts[finding_type] >= self._max_per_type:
            return "cap_exceeded"
        region = _to_region(bbox)
        if region is None:
            return None
        for existing in self._regions[finding_type]:
            if abs(existing.cx - region.cx) <= self._radius_px and abs(existing.cy - region.cy) <= self._radius_px:
                return "spatial_duplicate"
        return None

    def should_skip(self, finding_type: str, bbox: Optional[Dict]) -> bool:
        return self.skip_reason(finding_type, bbox) is not None

    def admit(
        self,
        finding_type: str,
        bbox: Optional[Dict],
        *,
        finding_id: str = "",
    ) -> bool:
        reason = self.skip_reason(finding_type, bbox, finding_id=finding_id)
        if reason:
            trace = get_trace()
            if trace and finding_id:
                parent_id = (self._parent_ids.get(finding_type) or [None])[-1]
                region = _to_region(bbox)
                trace.log_suppression(
                    original_finding_id=parent_id or finding_id,
                    suppressed_finding_id=finding_id,
                    suppression_reason=f"spatial:{reason}",
                    parent_group_id=parent_id,
                    same_bug_type=True,
                    distance_px=bbox_center_distance(
                        region.as_dict() if region else None,
                        self._regions[finding_type][-1].as_dict() if self._regions[finding_type] else None,
                    ),
                    spatial_region=region.as_dict() if region else None,
                )
            return False
        self._counts[finding_type] += 1
        region = _to_region(bbox)
        if region is not None:
            self._regions[finding_type].append(region)
        if finding_id:
            self._parent_ids[finding_type].append(finding_id)
        return True


def _to_region(bbox: Optional[Dict]) -> Optional[SuppressionRegion]:
    if not bbox:
        return None
    width = float(bbox.get("width", 0) or 0)
    height = float(bbox.get("height", 0) or 0)
    if width <= 0 or height <= 0:
        return None
    return SuppressionRegion(
        x=float(bbox.get("x", 0) or 0),
        y=float(bbox.get("y", 0) or 0),
        width=width,
        height=height,
    )
