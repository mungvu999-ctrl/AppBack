"""Nhận ra ảnh bản vẽ nằm ngang (xoay 90°/270°) từ dòng chữ, không OCR (NO-884).

`estimate_skew` cố ý gấp góc về `(-45°, 45°]`, nên ảnh xoay đúng 90° đo ra nghiêng 0°. Phép đo này bù chỗ đó bằng
hình học rẻ trên ảnh xám cạnh dài ≤ 4.000 px (`orientation_gray`; ở 2.000 px của bản làm việc chữ chỉ ~9 px):

1. Ký tự = thành phần liên thông của mực cỡ chữ (cạnh dài 5-80 px, đủ đặc). Nở theo một trục (ngang hay dọc) nối ký
   tự liền nhau thành **dòng**: khối có ≥ 3 ký tự, dài ≥ 2,5 lần bề ngang, bề ngang ≤ 2,2 cỡ chữ.
2. **Nằm ngang hay không** — chữ của dòng dài (≥ 5 ký tự: nhãn phòng, ghi chú; chữ kích thước dọc thường 3-4 chữ số)
   có tâm trong vùng giữa trang (bỏ 12 % mỗi mép: dải khung tên hay xoay dọc). Dọc gấp ≥ 4 lần ngang và ≥ 50 ký tự
   → nằm ngang; ngang gấp ≥ 4 lần dọc → đứng (hay lộn ngược); còn lại không kết luận.
3. **Chiều xoay** — chân chữ (đường cơ sở) thẳng, đỉnh chữ gồ ghề (chữ cao `b d h k l`), dấu tiếng Việt tách rời nằm
   phía đỉnh. Với dòng dọc: đỉnh quay phải gấp ≥ 3 lần quay trái → nội dung xoay 90° theo chiều kim đồng hồ, ngược
   lại → 270°; không đủ chênh → chỉ biết nằm ngang.

Đỉnh/chân trên dòng ngang không đủ tin để tách 180° khỏi 0° (ảnh đứng bị đoán lộn ngược quá nhiều), nên không báo
180°. Ngưỡng chọn trên ảnh render thật của bộ DN-/DM- (xoay làm nhãn tự do), kiểm lại trên bộ giữ riêng DN3- và DW-
(`changes/FIX-NO884.md`).
"""

import math
from dataclasses import dataclass
from typing import Final, Literal

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.vision.preprocess.types import RgbImage
from packages.vision.quality.metrics import ink_mask

ORIENTATION_LONG_EDGE_PX: Final = 4000
_CHAR_MIN_PX: Final = 5
_CHAR_MAX_PX: Final = 80
_CHAR_FILL: Final = 0.12
_MIN_CHARS: Final = 20
_GAP_FACTOR: Final = 0.6
_LINE_MIN_CHARS: Final = 3
_LINE_ELONGATION: Final = 2.5
_LINE_MAX_WIDTH: Final = 2.2
_LONG_LINE_CHARS: Final = 5
_EDGE_BAND: Final = 0.12
_DOMINANCE: Final = 4.0
_MIN_LONG_CHARS: Final = 50.0
_RAGGED_MIN: Final = 0.05
_MARK_MAX_FACTOR: Final = 0.45
_MARK_REACH: Final = 0.6
_DIRECTION_RATIO: Final = 3.0


@dataclass(frozen=True, slots=True)
class OrientationEstimate:
    """Ảnh nằm ngang hay không và (nếu rõ) góc nội dung đang xoay **theo chiều kim đồng hồ**.

    `quarter_turn`: `True` = chữ dài chạy dọc (ảnh nằm ngang), `False` = chạy ngang, `None` = không đủ chữ hay không
    hướng nào trội. `angle_deg` chỉ có khi `quarter_turn` và chiều đỉnh chữ đủ rõ; dựng thẳng = xoay ngược chiều kim
    đồng hồ đúng góc đó. `long_chars` = (ngang, dọc): số ký tự của dòng dài ở vùng giữa trang — bằng chứng của kết luận.
    """

    quarter_turn: bool | None
    angle_deg: Literal[90, 270] | None
    long_chars: tuple[float, float]


@dataclass(frozen=True, slots=True)
class _Glyphs:
    """Ký tự và dấu rời của một ảnh: hộp ký tự `(x, y, w, h)`, tâm ký tự, tâm dấu, cỡ chữ trung vị, mặt nạ ký tự."""

    boxes: NDArray[np.int32]
    centers: NDArray[np.int64]
    marks: NDArray[np.int64]
    size: float
    mask: NDArray[np.uint8]


@dataclass(frozen=True, slots=True)
class _Lines:
    """Dòng chữ theo một trục: nhãn khối đã nở, nhãn dòng của từng ký tự, số ký tự và cờ "là dòng" theo nhãn khối."""

    labels: NDArray[np.int32]
    stats: NDArray[np.int32]
    line_of: NDArray[np.int64]
    chars: NDArray[np.float64]
    is_line: NDArray[np.bool_]


def orientation_gray(img: RgbImage) -> NDArray[np.uint8]:
    """Ảnh xám để đo hướng: thu `INTER_AREA` về cạnh dài `ORIENTATION_LONG_EDGE_PX` (ảnh nhỏ hơn giữ nguyên)."""
    gray = np.asarray(cv2.cvtColor(img.pixels, cv2.COLOR_RGB2GRAY), dtype=np.uint8)
    long_edge = max(img.width_px, img.height_px)
    if long_edge <= ORIENTATION_LONG_EDGE_PX:
        return gray
    scale = ORIENTATION_LONG_EDGE_PX / long_edge
    size = (max(1, round(img.width_px * scale)), max(1, round(img.height_px * scale)))
    return np.asarray(cv2.resize(gray, size, interpolation=cv2.INTER_AREA), dtype=np.uint8)


def _glyphs(gray: NDArray[np.uint8]) -> _Glyphs | None:
    """Tách ký tự (cạnh dài 5-80 px, đủ đặc) và dấu rời (nhỏ hơn 0,45 cỡ chữ); dưới 20 ký tự → `None`."""
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(
        np.asarray(ink_mask(gray), dtype=np.uint8), connectivity=8
    )
    width, height, area = stats[:, 2], stats[:, 3], stats[:, 4]
    long_edge = np.maximum(width, height)
    is_char = (long_edge >= _CHAR_MIN_PX) & (long_edge <= _CHAR_MAX_PX) & (area >= _CHAR_FILL * width * height)
    is_char[0] = False
    chars = np.flatnonzero(is_char)
    if chars.size < _MIN_CHARS:
        return None
    size = float(np.median(long_edge[chars]))
    is_mark = long_edge < max(3.0, _MARK_MAX_FACTOR * size)
    is_mark[0] = False
    lut = np.zeros(count, np.uint8)
    lut[chars] = 255
    return _Glyphs(
        boxes=np.asarray(stats[chars, :4], dtype=np.int32),
        centers=np.asarray(np.round(centroids[chars]), dtype=np.int64),
        marks=np.asarray(np.round(centroids[is_mark]), dtype=np.int64),
        size=size,
        mask=np.asarray(lut[np.asarray(labels, dtype=np.int32)], dtype=np.uint8),
    )


def _lines(glyphs: _Glyphs, axis: Literal[0, 1]) -> _Lines:
    """Nở mặt nạ ký tự theo `axis` (0 ngang, 1 dọc) khoảng 0,6 cỡ chữ mỗi bên rồi gắn nhãn khối thành dòng."""
    gap = max(1, round(_GAP_FACTOR * glyphs.size))
    kernel = np.ones((1, 2 * gap + 1) if axis == 0 else (2 * gap + 1, 1), np.uint8)
    count, raw_labels, raw_stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(glyphs.mask, kernel), connectivity=8)
    labels = np.asarray(raw_labels, dtype=np.int32)
    stats = np.asarray(raw_stats, dtype=np.int32)
    height_px, width_px = labels.shape
    line_of = labels[glyphs.centers[:, 1].clip(0, height_px - 1), glyphs.centers[:, 0].clip(0, width_px - 1)]
    chars = np.bincount(line_of, minlength=count).astype(np.float64)
    along, across = (stats[:, 2], stats[:, 3]) if axis == 0 else (stats[:, 3], stats[:, 2])
    is_line = (chars >= _LINE_MIN_CHARS) & (along >= _LINE_ELONGATION * across)
    is_line &= across <= _LINE_MAX_WIDTH * glyphs.size
    is_line[0] = False
    return _Lines(labels, stats, np.asarray(line_of, dtype=np.int64), chars, is_line)


def _long_chars(lines: _Lines) -> float:
    """Số ký tự của dòng ≥ 5 ký tự có tâm nằm trong vùng giữa trang (bỏ dải `_EDGE_BAND` mỗi mép)."""
    height_px, width_px = lines.labels.shape
    x, y, w, h = (lines.stats[:, i].astype(np.float64) for i in range(4))
    cx, cy = (x + w / 2) / width_px, (y + h / 2) / height_px
    inner = (cx >= _EDGE_BAND) & (cx <= 1 - _EDGE_BAND) & (cy >= _EDGE_BAND) & (cy <= 1 - _EDGE_BAND)
    return float(lines.chars[lines.is_line & inner & (lines.chars >= _LONG_LINE_CHARS)].sum())


def _mean_abs_dev(
    edge: NDArray[np.float64], line_of: NDArray[np.int64], chars: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Độ lệch tuyệt đối trung bình của một mép ký tự quanh trung bình của dòng chứa nó (mỗi nhãn dòng một số)."""
    count = chars.size
    safe = np.maximum(chars, 1.0)
    mean = np.bincount(line_of, edge, count) / safe
    return np.asarray(np.bincount(line_of, np.abs(edge - mean[line_of]), count) / safe, dtype=np.float64)


def _marks_beside(glyphs: _Glyphs, lines: _Lines) -> tuple[float, float]:
    """Số dấu rời sát mép trái và mép phải của một dòng dọc trong 0,6 cỡ chữ.

    Dò từ dấu ra hai phía theo chiều ngang, từng bước một pixel; dòng gặp trước nhận dấu. Gặp dòng ở cả hai phía cùng
    bước (dấu nằm giữa hai dòng cách đều) thì bỏ: gán cho một phía cố định sẽ lệch kết quả theo hướng ảnh.
    """
    height_px, width_px = lines.labels.shape
    xs, ys = glyphs.marks[:, 0].clip(0, width_px - 1), glyphs.marks[:, 1].clip(0, height_px - 1)
    unassigned = np.ones(xs.size, bool)
    left = right = 0.0
    for step in range(1, math.ceil(_MARK_REACH * glyphs.size) + 1):
        line_right = lines.is_line[lines.labels[ys, (xs + step).clip(0, width_px - 1)]] & unassigned
        line_left = lines.is_line[lines.labels[ys, (xs - step).clip(0, width_px - 1)]] & unassigned
        left += float((line_right & ~line_left).sum())
        right += float((line_left & ~line_right).sum())
        unassigned &= ~(line_right | line_left)
    return left, right


def _top_side(glyphs: _Glyphs, lines: _Lines) -> tuple[float, float]:
    """Bằng chứng đỉnh chữ của dòng dọc quay (trái, phải): mỗi ký tự của dòng có mép đó gồ ghề hơn (độ lệch tuyệt đối
    trung bình chênh > 0,05 cỡ chữ) và mỗi dấu rời sát mép đó góp 1."""
    left_edge = glyphs.boxes[:, 0].astype(np.float64)
    right_edge = left_edge + glyphs.boxes[:, 2]
    ragged_left = _mean_abs_dev(left_edge, lines.line_of, lines.chars)
    diff = (ragged_left - _mean_abs_dev(right_edge, lines.line_of, lines.chars)) / glyphs.size
    marks_left, marks_right = _marks_beside(glyphs, lines)
    left = lines.chars[lines.is_line & (diff > _RAGGED_MIN)].sum() + marks_left
    right = lines.chars[lines.is_line & (diff < -_RAGGED_MIN)].sum() + marks_right
    return float(left), float(right)


def estimate_orientation(gray: NDArray[np.uint8]) -> OrientationEstimate:
    """Ảnh xám `gray` (thường là `orientation_gray`) có nằm ngang không, và xoay 90° hay 270° theo chiều kim đồng hồ.

    Dưới 20 ký tự (ảnh không chữ) → không kết luận gì. Luật ở docstring của module.
    """
    glyphs = _glyphs(gray)
    if glyphs is None:
        return OrientationEstimate(None, None, (0.0, 0.0))
    vertical = _lines(glyphs, 1)
    long_h, long_v = _long_chars(_lines(glyphs, 0)), _long_chars(vertical)
    evidence = (long_h, long_v)
    if long_h >= _DOMINANCE * long_v and long_h >= _MIN_LONG_CHARS:
        return OrientationEstimate(False, None, evidence)
    if long_v < _DOMINANCE * long_h or long_v < _MIN_LONG_CHARS:
        return OrientationEstimate(None, None, evidence)
    left, right = _top_side(glyphs, vertical)
    angle: Literal[90, 270] | None = None
    if right >= _DIRECTION_RATIO * left and right > 0:
        angle = 90
    elif left >= _DIRECTION_RATIO * right and left > 0:
        angle = 270
    return OrientationEstimate(True, angle, evidence)
