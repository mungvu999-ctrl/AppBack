"""Bộ chuyển lớp tầng của pipeline (mm) → `FloorObservation`, và chồng hai tầng từ lớp đó (NHA-11a, nợ NO-522).

`stack_pair` được viết cho quan sát lấy từ ảnh (mặt nạ, bong bóng, ô thang theo px). Lớp tầng đã ở mm thế giới, nên ở
đây vẽ ngược lại: tường thành mặt nạ ở `MM_PER_PX` mm/px, trục có nhãn thành bong bóng ở hai đầu trục, ô thang thành
hộp px. Cả hai tầng của một cặp vẽ trong **cùng một khung** (`frame`), nên dịch tính trên ảnh chính là dịch theo mm
thế giới, không cần đổi gốc. Lớp tầng không có cột và không có ảnh mực: đầu mối cột và lớp mực không dùng tới.

Lưới kiểm 25 mm làm đáp án luôn là bội 25 mm (lệch tới ~12 mm mỗi cặp, cộng dồn qua các tầng), nên đáp án được dò lại
±`FINE_RADIUS_MM` bước `FINE_STEP_MM` trên chính đường tâm tường (vector, mm) trước khi trả ra (`fine_shift`).

Trần: khung mỗi chiều quá `MAX_SIDE_MM` thì không trả lời. FFT của `stack_pair` cấp mảng theo cỡ khung, nên một toạ độ
lạ (tường ở km thứ 50) không được biến thành một mảng hàng GB trong worker.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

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
    Đáp án lưới của `stack_pair` được `fine_shift` mài trên đường tâm tường; độ tin, ứng viên, xác nhận, xung đột giữ
    nguyên (chấm ở lưới 25 mm). Chạy đồng bộ, nặng CPU (cỡ giây): nơi gọi trong `async` phải đẩy sang luồng (R-23).
    """
    box = frame(lower[0], upper[0])
    if box is None:
        return _NO_ANSWER
    result = stack_pair(observe(*lower, box), observe(*upper, box))
    if result.shift_mm is None:
        return result
    return replace(result, shift_mm=fine_shift(lower[0], upper[0], result.shift_mm))


# ---------- tinh chỉnh dưới lưới kiểm, trên đường tâm tường (mm) ----------

FINE_RADIUS_MM: Final = 25
"""Một bước lưới `layers.G`: đáp án lưới lệch đáp án thật tới G/2; nới gấp đôi cho làm tròn px của mặt nạ vẽ. Đã thử
±50 mm trên 33 cặp có đáp án: không thêm được gì, chỉ chậm gấp ~4 lần."""
FINE_STEP_MM: Final = 5
"""Bước dò mịn: dưới sai số vị trí tường của AI (~10 mm), mịn hơn chỉ tốn thời gian."""
FINE_SAMPLE_MM: Final = 50.0
"""Khoảng lấy mẫu dọc đường tâm tường tầng trên."""
FINE_NEAR_MM: Final = 150.0
"""Khoảng cách mỗi điểm kẹp ở mức này: tường không có ở tầng dưới (đổi công năng, ban công) góp một hằng số, không kéo
đáp án; điểm trong mức này mới tính là khớp."""
FINE_MIN_POINTS: Final = 40
"""Ít điểm khớp hơn (≈ 2 m tường) thì điểm số không đáng tin: giữ đáp án lưới."""
FINE_MIN_GAIN: Final = 0.1
"""Mỗi mm dời trên một trục phải giảm độ lệch trung bình ít nhất 0,1 mm, không thì trục đó giữ đáp án lưới. Tường hai
tầng không cùng chỗ thì điểm số gần phẳng và đáp án trôi: cặp DS-466 20→21 trôi x thêm 20 mm với lợi 0,065 mm/mm."""
FINE_MAX_PAIRS: Final = 100_000
"""Trần số cặp điểm - đoạn mỗi ứng viên: quá thì lấy thưa điểm đều nhau. Nhà thường (~30 tường) ở dưới trần; không có
trần thì 300 tường mất 49 s và 410 MB."""


def _segments(layer: SpatialLayer) -> NDArray[np.float64]:
    """Đường tâm mọi tường của lớp, mảng (m, 4) `x1, y1, x2, y2` mm."""
    return np.array(
        [(w.centreline.start.x, w.centreline.start.y, w.centreline.end.x, w.centreline.end.y) for w in layer.walls],
        dtype=np.float64,
    ).reshape(-1, 4)


def _samples(segs: NDArray[np.float64]) -> NDArray[np.float64]:
    """Điểm (k, 2) mỗi `FINE_SAMPLE_MM` dọc mỗi đoạn, gồm cả hai đầu; đoạn ngắn hơn bước vẫn cho hai đầu."""
    n = np.maximum(1, (np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]) // FINE_SAMPLE_MM).astype(np.intp))
    which = np.repeat(np.arange(len(segs)), n + 1)
    first = np.cumsum(n + 1) - (n + 1)
    t = (np.arange(len(which)) - first[which]) / n[which]
    start, end = segs[which, :2], segs[which, 2:]
    points: NDArray[np.float64] = start + (end - start) * t[:, None]
    return points


def _nearest(points: NDArray[np.float64], segs: NDArray[np.float64]) -> NDArray[np.float64]:
    """Khoảng cách (k,) từ mỗi điểm tới đoạn gần nhất; đoạn suy biến (hai đầu trùng) tính như một điểm."""
    a, d = segs[:, :2], segs[:, 2:] - segs[:, :2]
    length2 = (d * d).sum(axis=1)
    rel = points[:, None, :] - a[None, :, :]
    t = np.clip((rel * d).sum(axis=2) / np.where(length2 == 0, 1.0, length2), 0.0, 1.0)
    gap = rel - t[:, :, None] * d
    return np.sqrt((gap * gap).sum(axis=2)).min(axis=1)


def _misfit(points: NDArray[np.float64], segs: NDArray[np.float64]) -> float:
    """Trung bình khoảng cách mỗi điểm kẹp ở `FINE_NEAR_MM`; vô cùng khi ít hơn `FINE_MIN_POINTS` điểm khớp.

    Không dùng trung vị: khi ≥ nửa số điểm khớp nằm trên tường cùng một hướng, trung vị không đổi theo trục kia và trục
    đó trôi tự do trong cửa sổ dò. Trung bình cắt giữ phần đóng góp của tường hướng thiểu số.
    """
    dist = _nearest(points, segs)
    if np.count_nonzero(dist <= FINE_NEAR_MM) < FINE_MIN_POINTS:
        return math.inf
    return float(np.minimum(dist, FINE_NEAR_MM).mean())


def fine_shift(lower: SpatialLayer, upper: SpatialLayer, shift: tuple[int, int]) -> tuple[int, int]:
    """Tinh chỉnh dịch "dưới = trên + dịch" quanh đáp án `shift` trong ±`FINE_RADIUS_MM`, bước `FINE_STEP_MM`.

    Chấm trên đường tâm tường theo mm (không qua ảnh 25 mm/px); `shift` có thể lẻ (đề xuất từ thang/trục), lưới dò
    tính từ chính nó. Ứng viên xét từ gần `shift` ra xa: hoà điểm thì giữ ứng viên gần đáp án gốc. Không ứng viên nào
    đủ điểm khớp → trả `shift`. Trục nào dời mà lợi dưới `FINE_MIN_GAIN` (ít tường làm chứng, hay tường hai tầng lệch
    nhau) giữ đáp án lưới của trục đó.
    """
    segs, points = _segments(lower), _samples(_segments(upper))
    points = points[:: max(1, math.ceil(len(points) * len(segs) / FINE_MAX_PAIRS))]
    steps = np.arange(-FINE_RADIUS_MM, FINE_RADIUS_MM + 1, FINE_STEP_MM)
    offsets = sorted(((int(dx), int(dy)) for dx in steps for dy in steps), key=lambda o: math.hypot(*o))
    base = points + np.array(shift, dtype=np.float64)
    scores = [_misfit(base + np.array(o, dtype=np.float64), segs) for o in offsets]
    best = int(np.argmin(scores))
    if math.isinf(scores[best]):
        return shift
    dx, dy = offsets[best]
    without = dict(zip(offsets, scores, strict=True))
    keep_x = without[0, dy] - scores[best] >= FINE_MIN_GAIN * abs(dx)
    keep_y = without[dx, 0] - scores[best] >= FINE_MIN_GAIN * abs(dy)
    return shift[0] + dx * keep_x, shift[1] + dy * keep_y
