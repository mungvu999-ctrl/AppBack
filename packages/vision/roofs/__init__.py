"""Hình học mái thuần (NHA-02): đường bao phòng → đường bao mái → chữ nhật mái cho `roof_nodes`.

- `roof_outline(rooms_mm, grow_mm)` → đường bao phần nhà mái che, hoặc mã từ chối.
- `roof_rects(outline_mm)` → `RoofRects` cho `packages.domain.spatial.roof_nodes`, hoặc mã từ chối.
- `lower_outline(...)` → đường bao mái tầng thấp (NHA-12), `None` hay mã từ chối; `lower_excess_mm(...)` cho M-14.
"""

from packages.vision.roofs.rects import XY, RoofRefusal, lower_excess_mm, lower_outline, roof_outline, roof_rects

__all__ = ["XY", "RoofRefusal", "lower_excess_mm", "lower_outline", "roof_outline", "roof_rects"]
