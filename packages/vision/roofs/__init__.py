"""Hình học mái thuần (NHA-02): đường bao phòng → đường bao mái → chữ nhật mái cho `roof_nodes`.

- `roof_outline(rooms_mm, grow_mm)` → đường bao phần nhà mái che, hoặc mã từ chối.
- `walled_outline(rooms_mm, grow_mm, walls)` → như trên cho tầng có tường bao hở: chỉ nhận đường bao nằm trên tường.
- `mansard_band_mm(lower_mm, upper_mm)` → quãng ngang sườn Mansard: dải tầng dưới thò ra quanh tầng áp mái.
- `inside_frame(room_mm, others_mm)` → phòng nằm trong khung bao theo trục chính của các phòng khác (lô gia lõm).
- `roof_rects(outline_mm)` → `RoofRects` cho `packages.domain.spatial.roof_nodes`, hoặc mã từ chối.
- `open_rects(...)` → các chữ nhật mái bằng còn lại quanh các khối mái đọc trên tờ mái (MAI-01).
- `lower_outline(...)` → đường bao mái tầng thấp (NHA-12), `None` hay mã từ chối; `lower_excess_mm(...)` cho M-14.

Đọc tờ mặt bằng mái thành khối mái (MAI-01) ở các module `sheet` (đầu vào chính), `faces`, `planes`, `blocks`.
"""

from packages.vision.roofs.rects import (
    XY,
    RoofRefusal,
    WallLine,
    inside_frame,
    lower_excess_mm,
    lower_outline,
    mansard_band_mm,
    open_rects,
    roof_outline,
    roof_rects,
    walled_outline,
)

__all__ = [
    "XY",
    "RoofRefusal",
    "WallLine",
    "inside_frame",
    "lower_excess_mm",
    "lower_outline",
    "mansard_band_mm",
    "open_rects",
    "roof_outline",
    "roof_rects",
    "walled_outline",
]
