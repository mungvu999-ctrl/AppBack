"""Đọc bù lan can, bồn cây bo cong ở góc nhà mà mô hình tường bỏ sót (KHUNG-02).

Mô hình tường gần như chưa thấy tường cong nên ở ban công bo góc nó chỉ trả vài mảnh vụn dọc hai cạnh. Trên bản vẽ nét,
góc ấy là **hai cung một phần tư đồng tâm nét đậm**, nối tiếp tuyến với hai cặp nét thẳng. Cung đậm kép không trùng thứ
gì khác (cánh cửa, bàn tròn, bồn tắm vẽ một nét mảnh), nên nó làm mốc: tìm cung trước, rồi kéo thẳng ra hai phía tới chỗ
hết cặp nét. Trong mảng tô đen thì cung nào cũng đủ mực, nên giữa hai cung phải là giấy trắng; góc bị mép trang cắt mất
tâm, hay không cạnh nào chạy về nhà thì bỏ. Hàm thuần, đơn vị px trang.
"""

import itertools
import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

from apps.worker.pipeline_build.lost_walls import Mask, open_strokes
from packages.ml_contracts.artifacts import PointPx, WallPx

__all__ = ["round_corners", "tie_ends"]

_LEG_MM: Final = 500.0
"""Mặt ngoài phải thẳng ít nhất chừng này ở cả hai phía cung."""
_RADIUS_MM: Final = (600.0, 6000.0)
_THICK_MM: Final = (45.0, 340.0)
"""Bề dày phủ bì: lan can kính 50 đến thành bồn cây 300."""
_SLACK_PX: Final = 60
"""Nét thẳng "ăn" thêm vào cung tới khi cung lệch quá bề dày nét: bán kính thật dài hơn khoảng đo chừng này."""
_ARC_MIN: Final = 0.93
"""Phần cung phải có mực đậm (đường trục, chữ cắt qua không làm mất mực; cung đứt là thứ khác)."""
_HOLLOW_MAX: Final = 0.5
"""Phần mực nhiều nhất của đường cong chạy giữa hai cung: nhiều hơn là mảng tô đặc."""
_HOUSE_MM: Final = 1800.0
"""Tường ngắn hơn không tính là nhà: mô hình có khi đọc một ô của thước tỉ lệ thành tường."""
_HOME_MM: Final = 1000.0
"""Ít nhất một đỉnh của góc bo cách khung các tường nhà không quá chừng này."""
_NEAR_PX: Final = 2
_SAMPLES: Final = 96
_GAP_PX: Final = 4
_CONFIDENCE: Final = 0.5


type _XY = tuple[float, float]


@dataclass(frozen=True, slots=True)
class _Corner:
    """Góc bo: tâm, hướng từ tâm ra góc vuông (±1 mỗi trục), bán kính mặt ngoài và bề dày phủ bì."""

    x: float
    y: float
    right: int
    down: int
    radius: float
    thick: float

    @property
    def middle(self) -> float:
        """Bán kính tim tường."""
        return self.radius - self.thick / 2


def _share(ink: Mask, x: float, y: float, right: int, down: int, radius: float) -> float:
    """Phần có mực của cung một phần tư quanh `(x, y)` về phía `(right, down)`."""
    turn = np.linspace(0, math.pi / 2, _SAMPLES)
    cols = np.rint(x + right * radius * np.cos(turn)).astype(np.int64)
    rows = np.rint(y + down * radius * np.sin(turn)).astype(np.int64)
    inside = (cols >= 0) & (rows >= 0) & (cols < ink.shape[1]) & (rows < ink.shape[0])
    return float(ink[rows[inside], cols[inside]].sum()) / _SAMPLES


def _corners(solid: Mask, near: Mask, mm_per_px: float) -> Iterator[_Corner]:
    """Mọi góc bo của trang: hai nét thẳng vuông góc, cung ngoài tiếp tuyến với cả hai, rồi cung trong đồng tâm."""
    run_px, thick_px = max(3, round(_LEG_MM / mm_per_px)), _THICK_MM[0] / mm_per_px
    flat, upright = (open_strokes(ink, run_px, max(4.0, thick_px * 2)) for ink in (solid, solid.T))
    low, high = (limit / mm_per_px for limit in _RADIUS_MM)
    for h in flat:
        for v in upright:
            col, row = (v.top + v.bottom - 1) / 2, (h.top + h.bottom - 1) / 2
            # Nét đứng tả trong khung lật: `left`/`right` của nó là hàng đầu, hàng cuối.
            right, along = (1, col - h.right) if h.right < col else (-1, h.left - col)
            down, up = (1, row - v.right) if v.right < row else (-1, v.left - row)
            if min(along, up) < 0 or abs(along - up) > _SLACK_PX or not low - _SLACK_PX <= max(along, up) <= high:
                continue
            radii = range(math.floor(max(along, up, low)), math.ceil(max(along, up) + _SLACK_PX) + 1)
            fits = [r for r in radii if _share(near, col - right * r, row - down * r, right, down, r) >= _ARC_MIN]
            if not fits:
                continue
            radius = sum(fits) / len(fits)  # nét dày vài px nên vài bán kính cùng khớp: lấy giữa
            x, y = col - right * radius, row - down * radius
            if not (0 <= x < solid.shape[1] and 0 <= y < solid.shape[0]):  # mép trang cắt mất góc
                continue
            inner = range(math.ceil(thick_px), math.floor(_THICK_MM[1] / mm_per_px) + 1)
            shares = [_share(near, x, y, right, down, radius - gap) for gap in inner]
            # Cung trong dày vài px: lấy mép xa nhất của vệt đầu tiên đủ mực, trừ đi phần `near` đã nới.
            full = [gap for gap, part in zip(inner, shares, strict=True) if part >= _ARC_MIN and gap > 2 * _NEAR_PX + 1]
            if full:
                run = next((k for k in range(1, len(full)) if full[k] != full[k - 1] + 1), len(full))
                thick = sum(full[:run]) / run
                if _share(solid, x, y, right, down, radius - thick / 2) <= _HOLLOW_MAX:
                    yield _Corner(x, y, right, down, radius, thick)


def _leg(near: Mask, outer: float, inner: float, start: float, step: int) -> float:
    """Chỗ cặp nét ngang `outer`, `inner` hết liền, đi từ cột `start` theo `step`; đứt tới `_GAP_PX` thì bỏ qua."""
    rows = np.clip(np.rint([outer, inner]).astype(np.int64), 0, near.shape[0] - 1)
    both = near[rows].all(axis=0)
    at = last = round(start)
    while 0 <= at < both.size and abs(at - last) <= _GAP_PX:
        last = at if both[at] else last
        at += step
    return float(last)


def _side(near: Mask, mid: float, start: float, thick: float, out: int, back: int, turn_px: float) -> list[_XY]:
    """Các đỉnh tim của một cạnh, kể từ tiếp điểm `(start, mid)`, trong khung mà cạnh nằm ngang.

    `out`: phía mặt ngoài (±1 theo hàng), `back`: chiều đi xa cung (±1 theo cột). Hết cặp nét mà ở đó lan can rẽ vuông
    góc vào phía nhà thì đi tiếp một khúc: bồn cây chạy về tường nhà."""
    end = _leg(near, mid + out * thick / 2, mid - out * thick / 2, start, back)
    corner = end + back * thick / 2
    far = _leg(near.T, end, end + back * thick, mid - out * thick / 2, -out)
    if abs(far - mid) < turn_px:
        return [(start, mid), (end, mid)]
    return [(start, mid), (corner, mid), (corner, far)]


def _on_page(point: _XY, page: Mask) -> PointPx:
    """Điểm kẹp vào trong trang."""
    return PointPx(x=min(max(point[0], 0.0), page.shape[1] - 1), y=min(max(point[1], 0.0), page.shape[0] - 1))


def _walls(corner: _Corner, near: Mask, turn_px: float) -> list[WallPx]:
    """Cung và hai cạnh của góc bo; đỉnh nào tính ra ngoài trang thì kẹp về mép."""
    c, mid = corner, corner.middle
    line_y, line_x = c.y + c.down * mid, c.x + c.right * mid
    flat = _side(near, line_y, c.x, c.thick, c.down, -c.right, turn_px)
    upright = [(x, y) for y, x in _side(near.T, line_x, c.y, c.thick, c.right, -c.down, turn_px)]
    sagitta = -mid * (1 - math.sqrt(0.5)) * c.right * c.down  # lồi ra ngoài: quy ước ở `domain/spatial/arc.py`
    runs = [(b, a, 0.0) for a, b in reversed(list(itertools.pairwise(flat)))]
    runs += [(flat[0], upright[0], sagitta), *((a, b, 0.0) for a, b in itertools.pairwise(upright))]
    placed = [(_on_page(a, near), _on_page(b, near), bow) for a, b, bow in runs]
    return [
        WallPx(start=a, end=b, thickness_px=c.thick, confidence=_CONFIDENCE, sagitta_px=bow)
        for a, b, bow in placed
        if math.dist((a.x, a.y), (b.x, b.y)) >= 1  # sau khi kẹp: khúc sát mép trang có thể co về một điểm
    ]


def _tied(tip: _XY, back: _XY, walls: Sequence[WallPx], *, follow: bool) -> tuple[_XY, _XY]:
    """Cạnh `tip`-`back` (`tip` là đầu tự do) nối vào tường mà `tip` chạm; không chạm tường nào → như cũ.

    Tường vuông góc: cặp nét hết ở mặt tường nên `tip` dời vào tim. Tường nối tiếp thẳng hàng (`follow`: cạnh dính vào
    cung): cả cạnh lấy tim tường ấy, vì bước dựng sẽ gộp hai tường và bỏ lại cung ở tim cũ. Thiếu một trong hai thì vòng
    lan can hở, sân thượng bị chia.
    """
    if abs(tip[1] - back[1]) >= abs(tip[0] - back[0]):  # cạnh đứng: xét trên trang lật
        turned = [_flipped(wall) for wall in walls]
        (y, x), (back_y, back_x) = _tied((tip[1], tip[0]), (back[1], back[0]), turned, follow=follow)
        return (x, y), (back_x, back_y)
    at, line = tip
    for wall in walls:
        (ax, ay), (bx, by) = (wall.start.x, wall.start.y), (wall.end.x, wall.end.y)
        reach = wall.thickness_px / 2 + 2 * _NEAR_PX
        if abs(ax - bx) <= 1 and abs(ax - at) <= reach and min(ay, by) - reach <= tip[1] <= max(ay, by) + reach:
            at = ax
        elif (
            follow
            and abs(ay - by) <= 1
            and abs(ay - tip[1]) <= reach
            and min(abs(ax - tip[0]), abs(bx - tip[0])) <= 2 * reach
        ):
            line = ay
    return (at, line), (back[0], line)


def _placed(wall: WallPx, moved: Mapping[_XY, _XY]) -> WallPx:
    """Tường với hai đầu dời theo `moved`; điểm nối dùng chung nên các khúc vẫn liền nhau."""
    (ax, ay), (bx, by) = (moved.get((p.x, p.y), (p.x, p.y)) for p in (wall.start, wall.end))
    return wall.model_copy(update={"start": PointPx(x=ax, y=ay), "end": PointPx(x=bx, y=by)})


def _flipped(wall: WallPx) -> WallPx:
    """Tường trên trang lật (đổi x và y)."""
    ends = {"start": PointPx(x=wall.start.y, y=wall.start.x), "end": PointPx(x=wall.end.y, y=wall.end.x)}
    return wall.model_copy(update=ends)


def _house(walls: Sequence[WallPx], mm_per_px: float) -> tuple[float, float, float, float] | None:
    """Khung các tường dài, nới `_HOME_MM`; không có tường dài nào → `None`."""
    long_ = [
        p
        for w in walls
        if math.dist((w.start.x, w.start.y), (w.end.x, w.end.y)) * mm_per_px >= _HOUSE_MM
        for p in (w.start, w.end)
    ]
    if not long_:
        return None
    xs, ys, pad = [p.x for p in long_], [p.y for p in long_], _HOME_MM / mm_per_px
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def round_corners(dark: Mask, walls: Sequence[WallPx], mm_per_px: float) -> tuple[list[WallPx], list[WallPx]]:
    """(`walls` trừ mảnh vụn mô hình nằm trong thân góc bo, các khúc của góc bo đọc từ mực `dark` của trang).

    Nét mảnh được bỏ bằng nhân chữ thập: nhân vuông của `jambs.pen_ink` xoá luôn khúc chéo của cung đậm.
    """
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    solid = np.asarray(cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, cross) > 0)
    near, legs = (np.asarray(cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) for ink in (solid, dark))
    house = _house(walls, mm_per_px)
    if house is None:
        return list(walls), []
    found: list[WallPx] = []
    body: NDArray[np.uint8] = np.zeros(solid.shape, np.uint8)
    for corner in _corners(solid, near, mm_per_px):
        if body[int(np.clip(corner.y + corner.down * corner.middle, 0, solid.shape[0] - 1)), int(corner.x)]:
            continue
        added = _walls(corner, legs, _LEG_MM / mm_per_px)  # cạnh thẳng đã có cung làm mốc: mặt trong nét mảnh cũng nhận
        if not any(
            house[0] <= p.x <= house[2] and house[1] <= p.y <= house[3] for w in added for p in (w.start, w.end)
        ):
            continue
        found += added
        thick = math.ceil(corner.thick) + 2 * _NEAR_PX
        for wall in added:
            if wall.sagitta_px == 0:
                ends = [(round(p.x), round(p.y)) for p in (wall.start, wall.end)]
                cv2.line(body, ends[0], ends[1], 1, thick)
        angle = {(1, 1): 0, (-1, 1): 90, (-1, -1): 180, (1, -1): 270}[corner.right, corner.down]
        size = (round(corner.middle),) * 2
        cv2.ellipse(body, (round(corner.x), round(corner.y)), size, angle, 0, 90, 1, thick)
    if not found:
        return list(walls), []
    rows, cols = solid.shape

    def _inside(wall: WallPx) -> bool:
        """Cả hai đầu và giữa tường mô hình nằm trong thân các góc bo."""
        points = [wall.start, wall.end, PointPx(x=(wall.start.x + wall.end.x) / 2, y=(wall.start.y + wall.end.y) / 2)]
        return all(body[min(rows - 1, round(p.y)), min(cols - 1, round(p.x))] for p in points)

    return [wall for wall in walls if not _inside(wall)], found


def tie_ends(runs: Sequence[WallPx], walls: Sequence[WallPx], *, aligned: bool = False) -> list[WallPx]:
    """`runs` (góc bo, lan can đọc bù) với các đầu tự do nối vào `walls`; gọi sau khi mọi lan can đã đọc xong.

    `aligned`: cạnh rời cũng lấy tim tường nối tiếp; lệch tim thì bước khép khe dựng thêm tường song song chắn cửa.
    """
    joints = Counter((p.x, p.y) for wall in runs for p in (wall.start, wall.end))
    moved: dict[_XY, _XY] = {}
    for wall in runs:
        start, end = (wall.start.x, wall.start.y), (wall.end.x, wall.end.y)
        for tip, back in ((start, end), (end, start)):
            if joints[tip] == 1 and wall.sagitta_px == 0:
                moved[tip], moved[back] = _tied(
                    moved.get(tip, tip), moved.get(back, back), walls, follow=aligned or joints[back] > 1
                )
    return [_placed(wall, moved) for wall in runs]
