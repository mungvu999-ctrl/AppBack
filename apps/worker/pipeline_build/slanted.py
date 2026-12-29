"""Ô mở trên tường xiên: mô hình chỉ cho hộp thẳng trục gần vuông, còn khúc tường xiên hai bên khe hay bị bỏ sót.

Không có tường xiên thì bước gắn ô mở đẩy cửa sang vách ngang/dọc bên cạnh: thiếu cửa thật, thừa một cửa giả. Ở đây
hướng của tường đọc từ mực đậm của trang: khe hở đi qua tâm hộp, hai đầu gặp má tường, và bề rộng khe cùng bề dày má
dựng lại đúng cỡ của hộp. Hàm thuần, đơn vị px trang.
"""

import math
from collections.abc import Sequence
from typing import Final

import numpy as np
from numpy.typing import NDArray

from packages.ml_contracts.artifacts import DetectionPx, PointPx, WallPx

__all__ = ["slanted_walls"]

Mask = NDArray[np.bool_]

_LABELS: Final = frozenset({"door", "double_door", "window"})
_ANGLES: Final = tuple(math.radians(sign * step) for step in range(12, 79, 2) for sign in (1, -1))
"""Tường lệch trục dưới 12° cho hộp dẹt, các bước theo trục đọc được."""
_AXES: Final = (0.0, math.pi / 2)
"""Khe thẳng trục khớp hộp hơn mọi hướng xiên thì không có tường xiên nào (tt098: ô vuông trong tường dày)."""
_JAMB_MM: Final = 60.0
"""Má tường: mực đậm liền ≥ 60 mm sau mép khe (cùng thước `jambs._JAMB_MIN_MM`)."""
_WIDTH_MM: Final = (400.0, 3000.0)
_THICK_MM: Final = (60.0, 600.0)
_MISFIT_MAX: Final = 0.15
"""Khe + bề dày má dựng lại hộp lệch ≤ 15 % tổng hai cạnh. Hộp ôm cả cung mở của cửa thẳng trục không qua được: theo
đường chéo của nó chỉ một đầu gặp tường."""
_NEW_CONFIDENCE: Final = 0.5


def _solid_at(solid: Mask, xs: NDArray[np.float64], ys: NDArray[np.float64]) -> Mask:
    """Mực đậm tại các điểm (làm tròn px); ngoài trang tính là giấy trắng."""
    cols, rows = np.rint(xs).astype(int), np.rint(ys).astype(int)
    inside = (cols >= 0) & (rows >= 0) & (cols < solid.shape[1]) & (rows < solid.shape[0])
    found = np.zeros(xs.shape, dtype=np.bool_)
    found[inside] = solid[rows[inside], cols[inside]]
    return found


def _run(line: Mask, start: int, step: int) -> int:
    """Số ô `True` liên tiếp trong `line` kể từ `start`, đi theo `step` (±1)."""
    ahead = line[start::step] if start >= 0 else line[:0]
    stops = np.flatnonzero(~ahead)
    return int(stops[0]) if len(stops) else len(ahead)


def _gap_at(
    solid: Mask, centre: tuple[float, float], angle: float, reach: int, jamb: int
) -> tuple[int, int, float] | None:
    """Khe hở qua `centre` theo hướng `angle`: `(tới má trước, tới má sau, bề dày má mỏng hơn)` px.

    `None` khi tâm hộp nằm trên mực, hay một đầu không gặp má tường trong `reach`.
    """
    ux, uy = math.cos(angle), math.sin(angle)
    steps = np.arange(-reach, reach + 1, dtype=float)
    line = _solid_at(solid, centre[0] + ux * steps, centre[1] + uy * steps)
    ahead, behind = _run(~line, reach, 1), _run(~line, reach, -1)
    thick = []
    for side, away in ((1, ahead), (-1, behind)):
        if not away or _run(line, reach + side * away, side) < jamb:
            return None
        x, y = centre[0] + ux * side * (away + jamb / 2), centre[1] + uy * side * (away + jamb / 2)
        across = _solid_at(solid, x - uy * steps, y + ux * steps)
        thick.append(_run(across, reach, 1) + _run(across, reach, -1) - 1)
    return behind, ahead, float(min(thick))


def _slanted_wall(solid: Mask, det: DetectionPx, mm_per_px: float) -> WallPx | None:
    """Khúc tường xiên mà ô mở `det` đứng trên, từ má này tới má kia; hộp không khớp hướng nào → `None`."""
    box = det.box
    width, height = box.x_max - box.x_min, box.y_max - box.y_min
    centre = ((box.x_min + box.x_max) / 2, (box.y_min + box.y_max) / 2)
    jamb, reach = max(2, round(_JAMB_MM / mm_per_px)), round(math.hypot(width, height))
    best: tuple[float, float, WallPx] | None = None
    for angle in (*_AXES, *_ANGLES):
        gap = _gap_at(solid, centre, angle, reach, jamb)
        if gap is None:
            continue
        behind, ahead, thick = gap
        long, cos, sin = behind + ahead, math.cos(angle), abs(math.sin(angle))
        misfit = abs(width - long * cos - thick * sin) + abs(height - long * sin - thick * cos)
        sized = _WIDTH_MM[0] <= long * mm_per_px <= _WIDTH_MM[1] and _THICK_MM[0] <= thick * mm_per_px
        sized = sized and (angle in _AXES or thick * mm_per_px <= _THICK_MM[1])
        if not sized or misfit > _MISFIT_MAX * (width + height) or (best is not None and misfit >= best[0]):
            continue
        start, end = (
            PointPx(x=max(0.0, centre[0] + cos * along), y=max(0.0, centre[1] + math.sin(angle) * along))
            for along in (-behind, ahead)
        )
        best = (misfit, angle, WallPx(start=start, end=end, thickness_px=thick, confidence=_NEW_CONFIDENCE))
    return None if best is None or best[1] in _AXES else best[2]


def _same_gap(a: WallPx, b: WallPx) -> bool:
    """Hai tường qua cùng một khe (mô hình cho hai hộp trùng nhau): tâm cách nhau dưới nửa chiều dài."""
    apart = math.hypot(a.start.x + a.end.x - b.start.x - b.end.x, a.start.y + a.end.y - b.start.y - b.end.y) / 2
    return apart < math.hypot(b.end.x - b.start.x, b.end.y - b.start.y) / 2


def slanted_walls(solid: Mask, detections: Sequence[DetectionPx], mm_per_px: float) -> list[WallPx]:
    """Mỗi hộp ô mở gần vuông (dài < 2 lần rộng) nằm giữa hai má tường xiên → một tường qua khe cho nó gắn vào."""
    found: list[WallPx] = []
    for det in detections:
        width, height = det.box.x_max - det.box.x_min, det.box.y_max - det.box.y_min
        if det.label in _LABELS and max(width, height) < 2 * min(width, height):
            wall = _slanted_wall(solid, det, mm_per_px)
            if wall is not None and not any(_same_gap(wall, other) for other in found):
                found.append(wall)
    return found
