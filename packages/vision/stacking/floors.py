"""Bộ chuyển lớp tầng của pipeline (mm) → `FloorObservation`, và chồng hai tầng từ lớp đó (NHA-11a, nợ NO-522).

`stack_pair` được viết cho quan sát lấy từ ảnh (mặt nạ, bong bóng, ô thang theo px). Lớp tầng đã ở mm thế giới, nên ở
đây vẽ ngược lại: tường thành mặt nạ ở `MM_PER_PX` mm/px, trục có nhãn thành bong bóng ở hai đầu trục, ô thang thành
hộp px. Cả hai tầng của một cặp vẽ trong **cùng một khung** (`frame`), nên dịch tính trên ảnh chính là dịch theo mm
thế giới, không cần đổi gốc. Lớp tầng không có cột và không có ảnh mực: đầu mối cột và lớp mực không dùng tới.

Trần: khung mỗi chiều quá `MAX_SIDE_MM` thì không trả lời. FFT của `stack_pair` cấp mảng theo cỡ khung, nên một toạ độ
lạ (tường ở km thứ 50) không được biến thành một mảng hàng GB trong worker.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np

from packages.domain.drawing_set.stacking import stair_boxes
from packages.domain.spatial.model import Axis, SpatialLayer
from packages.vision.stacking.model import Box, Bubble, FloorObservation, StackResult
from packages.vision.stacking.pair import stack_pair

MM_PER_PX: Final = 25.0
"""Bằng bước lưới kiểm `layers.G`: vẽ mịn hơn không thêm thông tin cho bước kiểm, chỉ tốn FFT."""
MAX_SIDE_MM: Final = 50_000
"""Khung 50 m x 50 m (2 000 px) đã lớn hơn mặt bằng nhà ở; FFT cỡ đó vẫn dưới ~100 MB."""
_MARGIN_MM: Final = 1000.0  # khoảng trống quanh tường: nét dày và bước tinh chỉnh ±150 mm không chạm mép ảnh
_BUBBLE_MM: Final = 400.0  # bán kính bong bóng trục (≈ 4 mm giấy ở 1:100): ngưỡng gom hàng/cột của `axes_of`
_ON: Final = 255

Floor = tuple[SpatialLayer, Sequence[Axis]]
"""Một tầng: lớp (tường, phòng, đồ) và các trục định vị của tài liệu tầng."""

_NO_ANSWER: Final = StackResult(shift_mm=None, confidence=0.0)


@dataclass(frozen=True, slots=True)
class Frame:
    """Khung vẽ chung của một cặp tầng: gốc (mm thế giới ứng với px 0, 0) và cỡ ảnh (px)."""

    x0: float
    y0: float
    width_px: int
    height_px: int


def frame(*layers: SpatialLayer) -> Frame | None:
    """Khung bao đường tâm mọi tường của `layers`, nới `_MARGIN_MM`; `None` khi không có tường hay khung quá trần."""
    points = [(p.x, p.y) for layer in layers for w in layer.walls for p in (w.centreline.start, w.centreline.end)]
    if not points:
        return None
    xs, ys = zip(*points, strict=True)
    x0, y0 = min(xs) - _MARGIN_MM, min(ys) - _MARGIN_MM
    width, height = max(xs) + _MARGIN_MM - x0, max(ys) + _MARGIN_MM - y0
    if max(width, height) > MAX_SIDE_MM:
        return None
    return Frame(x0, y0, int(width // MM_PER_PX) + 1, int(height // MM_PER_PX) + 1)


def _px(x: float, y: float, box: Frame) -> tuple[float, float]:
    """Toạ độ mm thế giới → px của khung."""
    return (x - box.x0) / MM_PER_PX, (y - box.y0) / MM_PER_PX


def observe(layer: SpatialLayer, axes: Sequence[Axis], box: Frame) -> FloorObservation:
    """Quan sát của một tầng trong khung `box` (phải dựng từ chính lớp này, để mọi toạ độ nằm trong ảnh).

    Tường vẽ thẳng theo đường tâm với bề dày thật (ít nhất 1 px). shortcut: tường cong (`curve_offset_mm`) vẽ như dây
    cung — lệch tối đa bằng độ võng; nâng cấp khi pipeline sinh tường cong nhiều.
    """
    mask = np.zeros((box.height_px, box.width_px), np.uint8)
    for wall in layer.walls:
        a = _px(wall.centreline.start.x, wall.centreline.start.y, box)
        b = _px(wall.centreline.end.x, wall.centreline.end.y, box)
        width = max(1, round(wall.thickness_mm / MM_PER_PX))
        cv2.line(mask, (round(a[0]), round(a[1])), (round(b[0]), round(b[1])), _ON, thickness=width)
    radius = _BUBBLE_MM / MM_PER_PX
    bubbles = [
        Bubble(axis.label, *_px(end.x, end.y, box), radius) for axis in axes for end in (axis.line.start, axis.line.end)
    ]
    stairs = [Box(*_px(x0, y0, box), *_px(x1, y1, box)) for x0, y0, x1, y1 in stair_boxes(layer)]
    return FloorObservation(mm_per_px=MM_PER_PX, bubbles=bubbles, stairs=stairs, wall_mask=mask, mask_scale=1.0)


def stack_floors(lower: Floor, upper: Floor) -> StackResult:
    """Dịch (mm thế giới) đưa tầng trên lên tầng dưới — "dưới = trên + dịch" — kèm độ tin hai nguồn của `stack_pair`.

    Không trả lời khi không dựng được khung chung (không tường, quá trần) hay một tầng không đủ tường cho lớp kiểm.
    Chạy đồng bộ, nặng CPU (cỡ giây): nơi gọi trong `async` phải đẩy sang luồng (R-23).
    """
    box = frame(lower[0], upper[0])
    if box is None:
        return _NO_ANSWER
    return stack_pair(observe(*lower, box), observe(*upper, box))
