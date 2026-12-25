"""Đọc bù tường mảnh mà mô hình bỏ sót: lan can ban công, vách bên thang (KHUNG-01).

Mô hình tường đọc tốt tường nhà nhưng hay bỏ lan can 60-110 mm đứng rời. Trên bản vẽ nét, chúng vẫn vẽ bằng **hai nét
đậm song song liền suốt**, cùng loại bút với tường; đồ đạc, gạch lát, kính, tay vịn thang vẽ bút mảnh nên mặt nạ mực đậm
(`jambs._solid_ink`) đã xoá. Chỗ nào có cặp nét như vậy mà chưa có tường thì thêm tường.

Chỉ xét hướng ngang/dọc. Hàm thuần, đơn vị px trang.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.ml_contracts.artifacts import BoxPx, PointPx, WallPx

__all__ = ["lost_walls"]

Mask = NDArray[np.bool_]

_MIN_RUN_MM: Final = 900.0
"""Nét đậm ngắn hơn là má cửa, cột, ký hiệu mặt cắt."""
_REST_RUN_MM: Final = 750.0
"""Khúc còn lại của một nét ≥ `_MIN_RUN_MM` sau khi trừ phần đã có tường: ban công nông có lan can hông 0,8 m."""
_KNOWN_PAD_PX: Final = 3
"""Nới thân tường đã biết khi trừ mực: tim đo lệch vài px thì mép nét vẫn còn sót lại thành một nét giả."""
_THICK_MM: Final = (45.0, 260.0)
"""Bề dày phủ bì của cặp nét: lan can kính 50 đến tường 220."""
_SHARED_MIN: Final = 0.8
"""Hai mặt của một tường nằm cạnh nhau suốt nét ngắn hơn; nét kia có thể chạy tiếp thành mặt lan can bên thang."""
_FILL_MAX: Final = 0.6
"""Giữa hai mặt là trống hay gạch chéo thưa; đặc hơn là mảng đen (tường tô, cột), không phải cặp nét."""
_HEAVY_MIN: Final = 0.8
"""Ít nhất một mặt là nét đậm (`solid`) gần suốt chiều dài."""
_SOLID_BAR_MM: Final = 100.0
"""Vệt đặc dày từ chừng này là cả bức tường mảnh: tờ thu nhỏ (can05, 19 mm/px) hai nét dính làm một. Nét bao của tường
nhà chỉ dày 45-95 mm. Phải chạm một tường dài: thước tỉ lệ ở chân tờ cũng là các vệt đen dài đúng 1 m."""
_TOUCH_MM: Final = 300.0
"""Vệt đặc cách tường dài quá chừng này là vẽ rời: thước tỉ lệ, khung tên."""
_HOST_MIN_MM: Final = 1800.0
"""Tường ngắn hơn không làm chỗ tựa: mô hình có khi đọc một ô của thước tỉ lệ thành tường."""
_CONFIDENCE: Final = 0.5


@dataclass(frozen=True, slots=True)
class _Stroke:
    """Một nét đậm trong khung "dọc nét là cột": hàng `[top, bottom)`, cột `[left, right)`."""

    top: int
    bottom: int
    left: int
    right: int


def _open_rows(ink: Mask, run_px: int) -> NDArray[np.uint8]:
    """Chỉ giữ các khúc mực ngang liền ≥ `run_px`."""
    return np.asarray(cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, run_px), np.uint8)), np.uint8)


def _strokes(solid: Mask, run_px: int, thick_px: float) -> list[_Stroke]:
    """Nét ngang liền ≥ `run_px`, mỏng hơn `thick_px`, sắp từ trên xuống."""
    long_ = _open_rows(solid, run_px)
    _, _, stats, _ = cv2.connectedComponentsWithStats(long_, connectivity=4)
    found = [_Stroke(int(y), int(y + h), int(x), int(x + w)) for x, y, w, h, _ in stats[1:] if h < thick_px]
    return sorted(found, key=lambda s: (s.top, s.left))


def _pair(a: _Stroke, b: _Stroke, solid: Mask, thick_px: tuple[float, float]) -> _Stroke | None:
    """Dải tường giữa hai nét `a` (trên), `b` (dưới): đủ mỏng, chồng nhau, giữa không đặc, một mặt nét đậm."""
    left, right = max(a.left, b.left), min(a.right, b.right)
    if b.top <= a.bottom or not thick_px[0] <= b.bottom - a.top <= thick_px[1]:
        return None
    if right - left < _SHARED_MIN * min(a.right - a.left, b.right - b.left):
        return None
    if float(solid[a.bottom : b.top, left:right].mean()) > _FILL_MAX:
        return None
    # Lan can 60 mm vẽ mặt ngoài đậm, mặt trong mảnh hơn; tay vịn thang, đồ đạc thì cả hai mặt đều mảnh.
    if not any(solid[face.top : face.bottom, left:right].any(axis=0).mean() >= _HEAVY_MIN for face in (a, b)):
        return None
    return _Stroke(a.top, b.bottom, left, right)


def _meet(a: _Stroke, b: _Stroke) -> bool:
    """Hai dải chồng nhau dọc nét."""
    return min(a.right, b.right) > max(a.left, b.left)


def _covered(shape: tuple[int, ...], walls: Sequence[WallPx], boxes: Sequence[BoxPx] = ()) -> Mask:
    """Mặt nạ thân mọi tường đã biết và mọi hộp ô mở."""
    out = np.zeros(shape, np.uint8)
    for wall in walls:
        ends = [(round(p.x), round(p.y)) for p in (wall.start, wall.end)]
        cv2.line(out, ends[0], ends[1], 1, max(1, round(wall.thickness_px)) + 2 * _KNOWN_PAD_PX)
    for box in boxes:
        cv2.rectangle(out, (int(box.x_min), int(box.y_min)), (int(box.x_max), int(box.y_max)), 1, -1)
    return np.asarray(out > 0)


def _wall(band: _Stroke, axis: int) -> WallPx:
    """Dải → tường px; `axis` 1 = dải tìm trên trang lật."""
    across = (band.top + band.bottom) / 2
    start, end = ((across, x) if axis else (x, across) for x in (band.left, band.right))
    return WallPx(
        start=PointPx(x=start[0], y=start[1]),
        end=PointPx(x=end[0], y=end[1]),
        thickness_px=float(band.bottom - band.top),
        confidence=_CONFIDENCE,
    )


def _touches(bar: _Stroke, hosts: Mask, reach_px: int) -> bool:
    """Có tường dài trong tầm `reach_px` quanh vệt."""
    rows = slice(max(0, bar.top - reach_px), bar.bottom + reach_px)
    return bool(hosts[rows, max(0, bar.left - reach_px) : bar.right + reach_px].any())


def _is_leftover(bar: _Stroke, solid: Mask) -> bool:
    """Vệt là phần còn lại của một mảng đen (cột) bị thân tường cắt ngang: ngay cạnh nó vẫn đặc mực."""
    rows = [max(0, bar.top - _KNOWN_PAD_PX - 1), min(solid.shape[0] - 1, bar.bottom + _KNOWN_PAD_PX)]
    return bool(solid[rows, bar.left : bar.right].mean(axis=1).max() > _FILL_MAX)


def _bands(ink: Mask, solid: Mask, hosts: Mask, run_px: int, mm_per_px: float) -> list[_Stroke]:
    """Dải tường mảnh ngang của trang: cặp nét, ghép từ trên xuống; nét không cặp mà dày là vệt đặc. Mỗi khúc nét
    chỉ thuộc một dải, nhưng một nét dài làm mặt ngoài chung cho nhiều khúc lan can được.

    `ink` là các nét dài đã trừ tường có sẵn, `solid` là mực đậm còn nguyên."""
    thick_px = (_THICK_MM[0] / mm_per_px, _THICK_MM[1] / mm_per_px)
    strokes = _strokes(ink, run_px, thick_px[1])
    faces: list[list[_Stroke]] = [[] for _ in strokes]
    out: list[_Stroke] = []
    for i, upper in enumerate(strokes):
        for j in range(i + 1, len(strokes)):
            if strokes[j].top - upper.top > thick_px[1]:  # đã sắp theo `top`: các nét sau còn xa hơn
                break
            band = _pair(upper, strokes[j], solid, thick_px)
            if band is not None and not any(_meet(band, taken) for taken in (*faces[i], *faces[j])):
                faces[i].append(band)
                faces[j].append(band)
                out.append(band)
        if not faces[i]:
            thick = (upper.bottom - upper.top) * mm_per_px >= _SOLID_BAR_MM
            if thick and not _is_leftover(upper, solid) and _touches(upper, hosts, round(_TOUCH_MM / mm_per_px)):
                out.append(upper)
    return out


def lost_walls(
    solid: Mask, fine: Mask, walls: Sequence[WallPx], boxes: Sequence[BoxPx], mm_per_px: float
) -> list[WallPx]:
    """Tường mảnh vẽ bằng nét đậm mà `walls` chưa có, trong khung bao của `walls`; không có → `[]`.

    `solid` là mực đậm của trang, `fine` là mực gồm cả nét mảnh hơn một cỡ, `boxes` là hộp ô mở (kính, cánh lùa nằm
    trong tường có sẵn). Trả từng khúc còn thiếu, không trả lại phần mô hình đã đọc.
    """
    if not walls:
        return []
    run_px = max(3, round(_MIN_RUN_MM / mm_per_px))
    ends = np.array([(p.x, p.y) for wall in walls for p in (wall.start, wall.end)])
    low, high = ends.min(axis=0) - run_px, ends.max(axis=0) + run_px
    rest_px = max(3, round(_REST_RUN_MM / mm_per_px))
    # Vụn mỏng hơn nét lan can (mặt nạ dính vài px) sẽ bị bước dựng bỏ: không được tính là "đã có tường".
    covered = _covered(solid.shape, [w for w in walls if w.thickness_px * mm_per_px >= _THICK_MM[0]], boxes)
    long_ = [w for w in walls if math.dist((w.start.x, w.start.y), (w.end.x, w.end.y)) * mm_per_px >= _HOST_MIN_MM]
    hosts = _covered(solid.shape, long_, ())
    found: list[WallPx] = []
    for ink in (solid, fine):  # nét đậm trước: nét mảnh chạy sát lan can không được giành mặt của nó
        fresh = [
            _wall(band, axis)
            for axis, thin, heavy, known, host in (
                (0, ink, solid, covered, hosts),
                (1, ink.T, solid.T, covered.T, hosts.T),
            )
            # Trừ phần đã có tường trước khi ghép cặp: mặt ngoài lan can hay vẽ liền một nét với mặt ngoài tường nhà.
            for band in _bands((_open_rows(thin, run_px) > 0) & ~known, heavy, host, rest_px, mm_per_px)
        ]
        covered |= _covered(solid.shape, fresh, ())
        found += fresh
    mids = [np.array([(w.start.x + w.end.x) / 2, (w.start.y + w.end.y) / 2]) for w in found]
    return [w for w, mid in zip(found, mids, strict=True) if bool(((mid >= low) & (mid <= high)).all())]
