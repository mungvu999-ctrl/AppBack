"""Đọc bù lan can vẽ nét mảnh ở mép ngoài ban công, sân thượng (KHUNG-02).

`lost_walls` chỉ nhận cặp nét có ít nhất một mặt đậm, vì trong nhà cặp nét mảnh là đồ đạc, tay vịn, kính. Lan can sân
thượng của nhiều hồ sơ lại vẽ mảnh cả hai mặt. Ở đây chỗ đứng thay cho nét đậm: phía ngoài dải không còn tường nào, dải
tựa vào tường hay lan can khác ở hai chỗ cách xa nhau, và dải nằm trong khung các tường dài (thước tỉ lệ, khung
tên thì ở ngoài). Chỉ gọi cho tầng trên: ở tầng trệt bậc tam cấp, bó vỉa cũng là cặp nét mảnh ở mép ngoài.
Hàm thuần, đơn vị px trang.
"""

import math
from collections.abc import Sequence
from typing import Final

import numpy as np

from apps.worker.pipeline_build.lost_walls import Mask, Stroke, band_wall, open_rows, open_strokes, wall_mask
from packages.ml_contracts.artifacts import BoxPx, WallPx

__all__ = ["REAL_WALL_MM", "edge_rails"]

_RUN_MM: Final = 600.0
_THICK_MM: Final = (60.0, 250.0)
"""Hông ban công căn hộ ngắn 0,9 m và mỏng 67-85 mm: bỏ hông thì mặt trước không còn chỗ tựa (100 căn thực tế)."""
_PEN_MM: Final = 60.0
"""Nét dày hơn là vệt đặc, không phải mặt lan can."""
_SHARED_MIN: Final = 0.8
_ALONE_MM: Final = 250.0
"""Không nét liền thứ ba nào giữa hai mặt hay sát dải chừng này: khung kính, bậc thang, lam gỗ đều có."""
_CLEAR_MIN: Final = 0.95
"""Phần chiều dài mà phía ngoài không còn tường nào tới mép trang."""
_HELD_MM: Final = 300.0
_HELD_SPAN: Final = 0.5
"""Hai chỗ tựa xa nhất cách nhau ≥ nửa dải; mặt trước hay vẽ vượt quá hông nên không đòi tựa đúng ở hai đầu."""
_HUG_MAX: Final = 0.5
"""Quá nửa khúc giữa của dải nằm sát thân tường là nét chạy dọc tường (gạch chân chữ, phào), không phải lan can."""
_MARGIN_MM: Final = 2200.0
"""Lan can ở ngoài khung các tường dài không quá chừng này."""
REAL_WALL_MM: Final = 100.0
"""Tường mô hình mỏng hơn là mảnh vụn bám dọc nét: không tính là đã đọc, lan can không nối vào nó."""
_HOST_MM: Final = 1800.0

type _Band = tuple[int, Stroke]
"""Trục (1: tìm trên trang lật) và dải."""


def _outer_bands(ink: Mask, known: Mask, openings: Sequence[Stroke], run_px: int, mm_per_px: float) -> list[Stroke]:
    """Cặp nét ngang chưa có tường, một phía trống (không tường, không ô mở) tới mép trang."""
    low, high = (limit / mm_per_px for limit in _THICK_MM)
    strokes = open_strokes((open_rows(ink, run_px) > 0) & ~known, run_px, _PEN_MM / mm_per_px)
    gap = _ALONE_MM / mm_per_px
    pairs: list[Stroke] = []
    for i, a in enumerate(strokes):
        for b in strokes[i + 1 :]:
            if b.top - a.top > high:  # đã sắp theo `top`
                break
            left, right = max(a.left, b.left), min(a.right, b.right)
            shorter = min(a.right - a.left, b.right - b.left)
            if b.bottom - a.top < low or b.top <= a.bottom or right - left < max(run_px, _SHARED_MIN * shorter):
                continue
            around = (s for s in strokes if s not in (a, b) and s.bottom > a.top - gap and s.top < b.bottom + gap)
            if any(min(s.right, right) - max(s.left, left) > (right - left) / 2 for s in around):
                continue
            pairs.append(Stroke(a.top, b.bottom, left, right))
    out: list[Stroke] = []
    for band in pairs:
        columns = slice(band.left, band.right)
        up, down = known[: band.top, columns].any(axis=0), known[band.bottom :, columns].any(axis=0)
        for box in openings:  # hộp trùm lên chính dải thì bỏ qua: mô hình hay đọc lan can thành cửa sổ
            side = up if box.bottom <= band.top else down if box.top >= band.bottom else None
            if side is not None:
                side[max(0, box.left - band.left) : max(0, box.right - band.left)] = True
        blocked = min(float(up.mean()), float(down.mean()))
        if blocked <= 1 - _CLEAR_MIN and not any(_sliding(band, other, gap) for other in pairs):
            out.append(band)
    return out


def _sliding(a: Stroke, b: Stroke, reach_px: float) -> bool:
    """`a`, `b` là hai cánh cửa lùa: song song, lệch ray, so le và chồng nhau một đoạn ngắn hơn nửa cánh."""
    lap = min(a.right, b.right) - max(a.left, b.left)
    shorter = min(a.right - a.left, b.right - b.left)
    offset = abs(a.top + a.bottom - b.top - b.bottom) / 2
    return 0 <= lap < shorter / 2 and min(a.bottom - a.top, b.bottom - b.top) / 2 <= offset <= reach_px


def _held(bands: list[_Band], known: Mask, reach_px: int) -> list[_Band]:
    """Chỉ giữ dải tựa vào tường hay dải khác ở hai chỗ cách xa nhau; bỏ một dải thì xét lại các dải tựa vào nó."""
    while True:
        count = known.astype(np.int32)
        for axis, band in bands:
            (count.T if axis else count)[band.top : band.bottom, band.left : band.right] += 1
        kept: list[_Band] = []
        for axis, band in bands:
            page = (count.T if axis else count).copy()
            page[band.top : band.bottom, band.left : band.right] -= 1
            rows = slice(max(0, band.top - reach_px), band.bottom + reach_px)
            start, length = max(0, band.left - reach_px), band.right - band.left
            touched = np.flatnonzero(page[rows, start : band.right + reach_px].any(axis=0)) + start
            hugging = page[rows, band.left + length // 4 : band.right - length // 4].any(axis=0).mean() > _HUG_MAX
            if touched.size and touched[-1] - touched[0] >= _HELD_SPAN * length and not hugging:
                kept.append((axis, band))
        if len(kept) == len(bands):
            return kept
        bands = kept


def edge_rails(dark: Mask, walls: Sequence[WallPx], mm_per_px: float, boxes: Sequence[BoxPx] = ()) -> list[WallPx]:
    """Lan can nét mảnh ở mép ngoài mà `walls` chưa có.

    `boxes`: hộp ô mở, chỉ để biết phía ngoài dải còn mặt nhà (mặt bàn bếp quay ra vách kính không phải lan can).
    """
    real = [wall for wall in walls if wall.thickness_px * mm_per_px >= REAL_WALL_MM]
    long_ = [p for w in real if math.dist((w.start.x, w.start.y), (w.end.x, w.end.y)) * mm_per_px >= _HOST_MM
             for p in (w.start, w.end)]  # fmt: skip
    if not long_:
        return []
    run_px, known = max(3, round(_RUN_MM / mm_per_px)), wall_mask(dark.shape, real)
    sides = [tuple(round(v) for v in (box.y_min, box.y_max, box.x_min, box.x_max)) for box in boxes]
    openings = [Stroke(*side) for side in sides], [Stroke(*side[2:], *side[:2]) for side in sides]
    bands = [
        (axis, band)
        for axis, ink, body in ((0, dark, known), (1, dark.T, known.T))
        for band in _outer_bands(ink, body, openings[axis], run_px, mm_per_px)
    ]
    points = np.array([(p.x, p.y) for p in long_])
    margin = _MARGIN_MM / mm_per_px
    low, high = points.min(axis=0) - margin, points.max(axis=0) + margin
    found = [band_wall(band, axis) for axis, band in _held(bands, known, round(_HELD_MM / mm_per_px))]
    return [
        wall
        for wall in found
        if low[0] <= wall.start.x and wall.end.x <= high[0] and low[1] <= wall.start.y and wall.end.y <= high[1]
    ]
