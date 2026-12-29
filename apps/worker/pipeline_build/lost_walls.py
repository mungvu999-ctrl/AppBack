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

__all__ = ["Mask", "Stroke", "band_wall", "lost_walls", "open_rows", "open_strokes", "wall_mask", "without_filled"]

Mask = NDArray[np.bool_]

_MIN_RUN_MM: Final = 900.0
"""Nét đậm ngắn hơn là má cửa, cột, ký hiệu mặt cắt."""
_REST_RUN_MM: Final = 750.0
"""Khúc còn lại của một nét ≥ `_MIN_RUN_MM` sau khi trừ phần đã có tường: ban công nông có lan can hông 0,8 m."""
_RETURN_RUN_MM: Final = 350.0
"""Khúc lan can hông của ban công nông, sau khi trừ thân tường nhà và lan can trước."""
_RETURN_TIP_MM: Final = 80.0
"""Đầu khúc ngắn phải chạm tường đã biết trong tầm này."""
_RAIL_MM: Final = 170.0
"""Tường mỏng hơn là lan can hay vách; khúc ngắn giữa hai tường nhà là mẩu tường, tủ, hộp kỹ thuật."""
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
_FILLED_MM: Final = 400.0
"""Mô hình hay tô đặc cả lòng bồn cây thành một tường dày: từ chừng này mà lòng trống thì chưa phải tường đã đọc."""
_SOLID_BODY: Final = 0.6
"""Thân có quá chừng này mực đậm là trụ, tường tô đặc thật."""
_CONFIDENCE: Final = 0.5


@dataclass(frozen=True, slots=True)
class Stroke:
    """Một nét đậm trong khung "dọc nét là cột": hàng `[top, bottom)`, cột `[left, right)`."""

    top: int
    bottom: int
    left: int
    right: int


def open_rows(ink: Mask, run_px: int) -> NDArray[np.uint8]:
    """Chỉ giữ các khúc mực ngang liền ≥ `run_px`."""
    return np.asarray(cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, run_px), np.uint8)), np.uint8)


def open_strokes(solid: Mask, run_px: int, thick_px: float) -> list[Stroke]:
    """Nét ngang liền ≥ `run_px`, mỏng hơn `thick_px`, sắp từ trên xuống."""
    long_ = open_rows(solid, run_px)
    _, _, stats, _ = cv2.connectedComponentsWithStats(long_, connectivity=4)
    found = [Stroke(int(y), int(y + h), int(x), int(x + w)) for x, y, w, h, _ in stats[1:] if h < thick_px]
    return sorted(found, key=lambda s: (s.top, s.left))


def _pair(a: Stroke, b: Stroke, solid: Mask, thick_px: tuple[float, float]) -> Stroke | None:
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
    return Stroke(a.top, b.bottom, left, right)


def _meet(a: Stroke, b: Stroke) -> bool:
    """Hai dải chồng nhau dọc nét."""
    return min(a.right, b.right) > max(a.left, b.left)


def wall_mask(shape: tuple[int, ...], walls: Sequence[WallPx], boxes: Sequence[BoxPx] = ()) -> Mask:
    """Mặt nạ thân mọi tường đã biết và mọi hộp ô mở."""
    out = np.zeros(shape, np.uint8)
    for wall in walls:
        ends = [(round(p.x), round(p.y)) for p in (wall.start, wall.end)]
        cv2.line(out, ends[0], ends[1], 1, max(1, round(wall.thickness_px)) + 2 * _KNOWN_PAD_PX)
    for box in boxes:
        cv2.rectangle(out, (int(box.x_min), int(box.y_min)), (int(box.x_max), int(box.y_max)), 1, -1)
    return np.asarray(out > 0)


def band_wall(band: Stroke, axis: int) -> WallPx:
    """Dải → tường px; `axis` 1 = dải tìm trên trang lật."""
    across = (band.top + band.bottom) / 2
    start, end = ((across, x) if axis else (x, across) for x in (band.left, band.right))
    return WallPx(
        start=PointPx(x=start[0], y=start[1]),
        end=PointPx(x=end[0], y=end[1]),
        thickness_px=float(band.bottom - band.top),
        confidence=_CONFIDENCE,
    )


def _touches(bar: Stroke, hosts: Mask, reach_px: int) -> bool:
    """Có tường dài trong tầm `reach_px` quanh vệt."""
    rows = slice(max(0, bar.top - reach_px), bar.bottom + reach_px)
    return bool(hosts[rows, max(0, bar.left - reach_px) : bar.right + reach_px].any())


def _is_leftover(bar: Stroke, solid: Mask) -> bool:
    """Vệt là phần còn lại của một mảng đen (cột) bị thân tường cắt ngang: ngay cạnh nó vẫn đặc mực."""
    rows = [max(0, bar.top - _KNOWN_PAD_PX - 1), min(solid.shape[0] - 1, bar.bottom + _KNOWN_PAD_PX)]
    return bool(solid[rows, bar.left : bar.right].mean(axis=1).max() > _FILL_MAX)


def _bands(ink: Mask, solid: Mask, hosts: Mask, run_px: int, mm_per_px: float) -> list[Stroke]:
    """Dải tường mảnh ngang của trang: cặp nét, ghép từ trên xuống; nét không cặp mà dày là vệt đặc. Mỗi khúc nét
    chỉ thuộc một dải, nhưng một nét dài làm mặt ngoài chung cho nhiều khúc lan can được.

    `ink` là các nét dài đã trừ tường có sẵn, `solid` là mực đậm còn nguyên."""
    thick_px = (_THICK_MM[0] / mm_per_px, _THICK_MM[1] / mm_per_px)
    strokes = open_strokes(ink, run_px, thick_px[1])
    faces: list[list[Stroke]] = [[] for _ in strokes]
    out: list[Stroke] = []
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


def _is_hollow(wall: WallPx, solid: Mask) -> bool:
    """Trên bản vẽ, thân tường mô hình phần lớn là giấy trắng."""
    core = wall.model_copy(update={"thickness_px": wall.thickness_px / 4})  # chỉ lõi: hai thành bồn cây cũng là mực
    body = wall_mask(solid.shape, [core], ())
    return bool(body.any()) and float(solid[body].mean()) < _SOLID_BODY


def _short_returns(
    ink: Mask, solid: Mask, walls: Sequence[WallPx], boxes: Sequence[BoxPx], mm_per_px: float
) -> list[WallPx]:
    """Khúc lan can ngắn quay về nhà: cặp nét ngắn hơn `_MIN_RUN_MM` nhưng cả hai đầu đều tựa vào tường đã biết, ít nhất
    một đầu tựa vào lan can. `ink` gồm cả nét mảnh, `solid` là mực đậm.
    """
    run_px, reach = max(3, round(_RETURN_RUN_MM / mm_per_px)), max(2, round(_RETURN_TIP_MM / mm_per_px))
    known, bodies = wall_mask(solid.shape, walls, boxes), wall_mask(solid.shape, walls, ())
    rails = wall_mask(solid.shape, [w for w in walls if w.thickness_px * mm_per_px <= _RAIL_MM], ())
    none = np.zeros(solid.shape, np.bool_)
    found: list[WallPx] = []
    for axis, thin, heavy, taken, body, rail in (
        (0, ink, solid, known, bodies, rails),
        (1, ink.T, solid.T, known.T, bodies.T, rails.T),
    ):
        fresh = (open_rows(thin, run_px) > 0) & ~taken
        for band in _bands(fresh, heavy, none, run_px, mm_per_px):
            rows = slice(band.top, band.bottom)
            tips = (slice(max(0, band.left - reach), band.left), slice(band.right, band.right + reach))
            if (band.right - band.left) * mm_per_px >= _MIN_RUN_MM:
                continue
            if all(body[rows, tip].any() for tip in tips) and any(rail[rows, tip].any() for tip in tips):
                found.append(band_wall(band, axis))
    return found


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
    sizes = [w.thickness_px * mm_per_px for w in walls]
    read = [
        w
        for w, mm in zip(walls, sizes, strict=True)
        if mm >= _THICK_MM[0] and not (mm >= _FILLED_MM and _is_hollow(w, solid))
    ]
    covered = wall_mask(solid.shape, read, boxes)
    long_ = [w for w in walls if math.dist((w.start.x, w.start.y), (w.end.x, w.end.y)) * mm_per_px >= _HOST_MIN_MM]
    hosts = wall_mask(solid.shape, long_, ())
    found: list[WallPx] = []
    for ink in (solid, fine):  # nét đậm trước: nét mảnh chạy sát lan can không được giành mặt của nó
        fresh = [
            band_wall(band, axis)
            for axis, thin, heavy, known, host in (
                (0, ink, solid, covered, hosts),
                (1, ink.T, solid.T, covered.T, hosts.T),
            )
            # Trừ phần đã có tường trước khi ghép cặp: mặt ngoài lan can hay vẽ liền một nét với mặt ngoài tường nhà.
            for band in _bands((open_rows(thin, run_px) > 0) & ~known, heavy, host, rest_px, mm_per_px)
        ]
        covered |= wall_mask(solid.shape, fresh, ())
        found += fresh
    found += _short_returns(solid | fine, solid, (*walls, *found), boxes, mm_per_px)
    mids = [np.array([(w.start.x + w.end.x) / 2, (w.start.y + w.end.y) / 2]) for w in found]
    return [w for w, mid in zip(found, mids, strict=True) if bool(((mid >= low) & (mid <= high)).all())]


def _spans(wall: WallPx) -> tuple[bool, float, float, float] | None:
    """Tường thẳng ngang/dọc → (đứng?, toạ độ tim, đầu, cuối); tường chéo, cong → `None`."""
    (ax, ay), (bx, by) = (wall.start.x, wall.start.y), (wall.end.x, wall.end.y)
    if wall.sagitta_px != 0 or min(abs(ax - bx), abs(ay - by)) > 1:
        return None
    upright = abs(ax - bx) < abs(ay - by)
    return (True, ax, min(ay, by), max(ay, by)) if upright else (False, ay, min(ax, bx), max(ax, bx))


def without_filled(walls: Sequence[WallPx], found: Sequence[WallPx], mm_per_px: float) -> list[WallPx]:
    """`walls` bỏ các mảng dày mà trong thân đã đọc được hai thành riêng (`found`): bồn cây bị mô hình tô đặc."""
    bands = [span for wall in found if (span := _spans(wall)) is not None]

    def _is_filled(wall: WallPx) -> bool:
        """Hai dải trong thân, mỗi dải chạy gần suốt chiều dài mảng."""
        own = _spans(wall)
        if own is None or wall.thickness_px * mm_per_px < _FILLED_MM:
            return False
        upright, across, low, high = own
        inside = [b for b in bands if b[0] == upright and abs(b[1] - across) <= wall.thickness_px / 2 + _KNOWN_PAD_PX]
        return sum(min(b[3], high) - max(b[2], low) >= _SHARED_MIN * (high - low) for b in inside) >= 2

    return [wall for wall in walls if not _is_filled(wall)]
