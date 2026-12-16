"""Dò thang trên ảnh render mặt bằng bằng hình học thuần, không mô hình (NHA-55, đóng NO-528).

- `find_stairs(gray, mm_per_px)` → `Stairwell` (vế bậc song song gộp thành ô thang, hộp px).
- `merge_flights(dets, mm_per_px)` → nối hai nửa của một vế; chạy trước bộ lọc.
- `filter_stairs(gray, mm_per_px, dets, texts, walls)` → `StairCheck` (giữ/loại, lý do, điểm, bằng chứng).
- `find_curved_stairs(gray, mm_per_px)` → `CurvedStair` (quạt bậc toả tròn).
- `plan_stairs(gray, mm_per_px, texts)` → chuỗi đã đo cho mặt bằng sản phẩm (NHA-56): xoá chữ, dò, gộp, lọc.

Đầu vào cho `packages.domain.drawing_set.cores` (K-32e): chỉ ô `kind == "stair"` (≥ 5 bậc) và quạt ≥ 5 bậc; đổi hộp
px sang mm ở nơi gọi.
"""

from packages.vision.stairs.curved import find_curved_stairs
from packages.vision.stairs.filters import filter_stairs, merge_flights
from packages.vision.stairs.plan import erase_texts, plan_stairs
from packages.vision.stairs.straight import find_stairs
from packages.vision.stairs.types import Box, CurvedStair, StairCheck, Stairwell, TextBox

__all__ = [
    "Box",
    "CurvedStair",
    "StairCheck",
    "Stairwell",
    "TextBox",
    "erase_texts",
    "filter_stairs",
    "find_curved_stairs",
    "find_stairs",
    "merge_flights",
    "plan_stairs",
]
