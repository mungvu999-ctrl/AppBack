"""Mặt phẳng mái (`planes`) → khối mái: chữ nhật mép mái, mỗi phía một mặt dốc hoặc một đầu hồi (MAI-01).

Mái nhà ghép từ các khối chữ nhật chồng lên nhau, mặt trên cùng là bao trên của chúng; tờ mái chỉ vẽ phần nhìn thấy.
Khối được dựng lại từ quan hệ **lồi** giữa các mặt (nóc, hip): mỗi khối có nhiều nhất một mặt mỗi hướng, mọi mặt của nó
nối nhau bằng cạnh lồi chạm nhau; khe (cạnh lõm) luôn là chỗ hai khối cắt nhau. Một mặt được thuộc hai khối khi hai khối
thẳng mép (mái phụ kéo từ mái chính). Phía không có mặt nào là đầu hồi, hoặc phần chui dưới khối khác.
"""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Final

import numpy as np
from numpy.typing import NDArray
from shapely import contains_xy
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

from packages.vision.roofs.faces import DOWN, Face, Vec
from packages.vision.roofs.marks import NO_MARKS, HouseMarks
from packages.vision.roofs.planes import XY, Edge, Plane, RoofText, hip_ratio, is_ridge, roof_planes

__all__ = ["Block", "Side", "roof_blocks"]

_TOUCH: Final = 200.0
"""mm: đầu hai cạnh lồi gần hơn mức này là gặp nhau ở một đỉnh nóc."""
_SAME_Z: Final = 100.0
_MIN_AREA: Final = 1.0e6
_MIN_WIDTH: Final = 300.0
"""Mặt đứng một mình nhỏ hơn 1 m² hay hẹp hơn 300 mm là gờ tường, ô cửa mái, mảnh vụn: không phải khối."""
_HIDDEN_HIP: Final = 500.0
_CAP_DROP: Final = 300.0
_GRID: Final = 200.0
_FIT_Z: Final = 150.0
_PRUNE: Final = 0.002


@dataclass(frozen=True, slots=True)
class Side:
    """Mặt dốc ở một phía của khối: `tan` dốc và cao độ mép mái `eave` (mm)."""

    tan: float
    eave: float


@dataclass(frozen=True, slots=True)
class Block:
    """Một khối mái trên tờ (mm tờ, y xuống dưới): chữ nhật mép mái, các mặt dốc theo hướng nước, `cap` = cao độ mặt
    bằng cắt đỉnh (mái Mansard, `None` khi không có), `level` = cao độ là cốt thật (sai thì chỉ đúng tương đối),
    `doubts` = điều chưa có bằng chứng thứ hai (`Plane.doubts`)."""

    x0: float
    y0: float
    x1: float
    y1: float
    sides: dict[Vec, Side]
    cap: float | None = None
    level: bool = True
    doubts: frozenset[str] = frozenset()

    def edge(self, down: Vec) -> float:
        """Vị trí mép mái phía `down`, đo theo `điểm · down`."""
        return {(1, 0): self.x1, (-1, 0): -self.x0, (0, 1): self.y1, (0, -1): -self.y0}[down]

    def height(self, x: NDArray[np.float64], y: NDArray[np.float64]) -> NDArray[np.float64]:
        """Cao độ mặt khối tại các điểm (mm); ngoài chữ nhật là `-inf`."""
        z = np.full(np.shape(x), np.inf if self.cap is None else self.cap)
        for down, side in self.sides.items():
            z = np.minimum(z, side.eave + side.tan * (self.edge(down) - (x * down[0] + y * down[1])))
        inside = (x >= self.x0) & (x <= self.x1) & (y >= self.y0) & (y <= self.y1)
        return np.where(inside, z, -np.inf)


@dataclass(slots=True)
class _Slab:
    """Các ô cùng một mặt phẳng (cùng hướng, dốc, cao độ), gộp làm một."""

    plane: Plane
    parts: list[int] = field(default_factory=list)
    shapes: list[Polygon] = field(default_factory=list)

    def z(self, point: XY) -> float:
        """Cao độ mặt phẳng tại một điểm."""
        return self.plane.top - self.plane.tan * (point[0] * self.plane.down[0] + point[1] * self.plane.down[1])

    @property
    def shape(self) -> Polygon | MultiPolygon:
        """Phần nhìn thấy của mặt."""
        merged = unary_union(self.shapes)
        assert isinstance(merged, Polygon | MultiPolygon)  # noqa: S101 - hợp đa giác luôn là đa giác
        return merged

    def reach(self, down: Vec) -> float:
        """Điểm xa nhất của phần nhìn thấy theo hướng `down`."""
        x0, y0, x1, y1 = self.shape.bounds
        return max(x0 * down[0], x1 * down[0]) + max(y0 * down[1], y1 * down[1])


@dataclass(frozen=True, slots=True)
class _Link:
    """Cạnh liền cao độ giữa hai mặt đã gộp; `convex` là nóc/hip, ngược lại là khe."""

    a: int
    b: int
    ends: tuple[XY, XY]
    convex: bool
    ridge: bool


def _coplanar(slab: _Slab, plane: Plane) -> bool:
    """Ô `plane` nằm trên mặt phẳng của `slab`: cùng hướng, dốc, cao độ; chỉ so cao độ khi hai bên có chung gốc."""
    centre = plane.shape.centroid
    point = (centre.x, centre.y)
    tied = slab.plane.group == plane.group or (slab.plane.level and plane.level)
    same = tied and slab.plane.down == plane.down and abs(slab.plane.tan - plane.tan) < 0.05 * plane.tan
    return same and abs(slab.z(point) - _Slab(plane).z(point)) < _SAME_Z


def _slabs(planes: Sequence[Plane]) -> tuple[list[_Slab], dict[int, int]]:
    """Gộp ô đồng phẳng; trả các mặt và `ô → mặt`."""
    slabs: list[_Slab] = []
    home: dict[int, int] = {}
    for index, plane in enumerate(planes):
        number = next((k for k, slab in enumerate(slabs) if _coplanar(slab, plane)), len(slabs))
        if number == len(slabs):
            slabs.append(_Slab(plane))
        slabs[number].parts.append(index)
        slabs[number].shapes.append(plane.shape)
        home[index] = number
    return slabs, home


def _links(slabs: Sequence[_Slab], home: dict[int, int], edges: Sequence[Edge]) -> list[_Link]:
    """Cạnh nóc, hip, khe giữa các mặt đã gộp, dài trước."""
    out: list[_Link] = []
    for edge in sorted(edges, key=lambda edge: -edge.length):
        if edge.j < 0 or home[edge.i] == home[edge.j]:
            continue
        a, b = slabs[home[edge.i]].plane, slabs[home[edge.j]].plane
        ridge = is_ridge(edge, a.down, b.down)
        if (a.group != b.group and not (a.level and b.level)) or not (
            ridge or hip_ratio(edge, a.down, b.down) is not None
        ):
            continue
        middle = ((edge.a[0] + edge.b[0]) / 2, (edge.a[1] + edge.b[1]) / 2)
        if abs(slabs[home[edge.i]].z(middle) - slabs[home[edge.j]].z(middle)) > _FIT_Z:
            continue
        bend = sum((a.tan * a.down[k] - b.tan * b.down[k]) * edge.normal[k] for k in (0, 1))
        out.append(_Link(home[edge.i], home[edge.j], (edge.a, edge.b), bend < 0, ridge))
    return out


def _off_line(point: XY, ends: tuple[XY, XY]) -> float:
    """Khoảng cách từ `point` tới đường thẳng qua `ends`."""
    (ax, ay), (bx, by) = ends
    return abs((point[0] - ax) * (by - ay) - (point[1] - ay) * (bx - ax)) / math.dist(*ends)


def _touches(link: _Link, inner: Sequence[_Link]) -> bool:
    """`link` (hay phần kéo dài của nó, khi đoạn giữa bị khối khác che) đi qua một đầu của các cạnh lồi trong khối."""
    points = [point for other in inner for point in other.ends]
    return any(_off_line(point, link.ends) < _TOUCH / 2 for point in points) and any(
        min(math.dist(point, end) for end in link.ends) < _TOUCH or link.ridge is False for point in points
    )


def _members(seed: _Link, slabs: Sequence[_Slab], links: Sequence[_Link]) -> list[int]:
    """Các mặt của khối chứa cạnh `seed`: thêm dần mặt có cạnh lồi chạm đỉnh nóc của khối; sau đó mặt có hip với mọi mặt
    vuông hướng đã có (vành mái Mansard: các hip không gặp nhau ở nóc)."""
    members = [seed.a, seed.b]
    valley = {frozenset((link.a, link.b)) for link in links if not link.convex}
    convex = {frozenset((link.a, link.b)) for link in links if link.convex}
    for loose in (False, True):
        grown = True
        while grown:
            grown = False
            inner = [link for link in links if link.convex and link.a in members and link.b in members]
            downs = {slabs[k].plane.down for k in members}
            for link in links:
                if not link.convex or (link.a in members) == (link.b in members):
                    continue
                new = link.b if link.a in members else link.a
                down = slabs[new].plane.down
                if down in downs or any(frozenset((new, k)) in valley for k in members):
                    continue
                across = [k for k in members if slabs[k].plane.down not in (down, (-down[0], -down[1]))]
                if all(frozenset((new, k)) in convex for k in across) if loose else _touches(link, inner):
                    members.append(new)
                    grown = True
                    break
    return members


def _groups(slabs: Sequence[_Slab], links: Sequence[_Link]) -> list[list[int]]:
    """Tập mặt của từng khối: mọi cạnh lồi nằm trọn trong ít nhất một khối, nóc dài xét trước."""
    out: list[list[int]] = []
    for link in sorted((link for link in links if link.convex), key=lambda link: not link.ridge):
        if not any(link.a in group and link.b in group for group in out):
            out.append(_members(link, slabs, links))
    alone = set(range(len(slabs))) - {index for group in out for index in group}
    return [*out, *([index] for index in sorted(alone))]


def _hidden_sides(
    members: Sequence[int], slabs: Sequence[_Slab], edges: Sequence[Edge], have: set[Vec]
) -> Iterator[tuple[Vec, float]]:
    """`(hướng, tan)` của mặt khối không khép được trên tờ (mép bị giàn hoa, chữ đè): hip của một mặt nhìn ra ngoài mái
    thì bên kia hip phải còn một mặt nữa."""
    parts = {part for k in members for part in slabs[k].parts}
    plane_of = {part: slabs[k].plane for k in members for part in slabs[k].parts}
    for edge in edges:
        if edge.i not in parts or edge.j >= 0 or not edge.diagonal or edge.length < _HIDDEN_HIP:
            continue
        plane = plane_of[edge.i]
        for down in DOWN:
            ratio = None if down in have else hip_ratio(edge, plane.down, down)
            if ratio is not None and edge.normal[0] * down[0] + edge.normal[1] * down[1] > 0:
                yield down, plane.tan * ratio


def _block(
    members: Sequence[int],
    slabs: Sequence[_Slab],
    links: Sequence[_Link],
    edges: Sequence[Edge],
    shared: set[int],
) -> Block:
    """Khối từ tập mặt: mép mỗi phía theo mặt của phía đó; phía trống theo đầu nóc và phần nhìn thấy của mặt riêng."""
    points = [point for link in links if link.convex and link.a in members and link.b in members for point in link.ends]
    own = [k for k in members if k not in shared] or list(members)
    by_down = {slabs[k].plane.down: slabs[k] for k in members}
    reach: dict[Vec, float] = {}
    for down in DOWN:
        ends = [point[0] * down[0] + point[1] * down[1] for point in points]
        reach[down] = (
            by_down[down].reach(down) if down in by_down else max([*ends, *(slabs[k].reach(down) for k in own)])
        )
    sides = {
        down: Side(slab.plane.tan, slab.plane.top - slab.plane.tan * reach[down]) for down, slab in by_down.items()
    }
    level = all(slabs[k].plane.level for k in members)
    lowest = min(side.eave for side in sides.values())
    for down, tan in _hidden_sides(members, slabs, edges, set(sides)):
        sides.setdefault(down, Side(tan, lowest))
    block = Block(-reach[(-1, 0)], -reach[(0, -1)], reach[(1, 0)], reach[(0, 1)], sides, None, level)
    peak = max(
        slabs[k].plane.top + slabs[k].plane.tan * slabs[k].reach((-d[0], -d[1]))
        for k in members
        for d in [slabs[k].plane.down]
    )
    doubts = frozenset[str]().union(*(slabs[k].plane.doubts for k in members))
    return Block(block.x0, block.y0, block.x1, block.y1, sides, _cap(block, peak), level, doubts)


def _cap(block: Block, peak: float) -> float | None:
    """Cao độ mặt bằng cắt đỉnh khối: các mặt nhìn thấy dừng ở `peak` thấp hơn hẳn chỗ chúng gặp nhau (Mansard)."""
    if len(block.sides) < 2:
        return None
    x, y = np.meshgrid(np.linspace(block.x0, block.x1, 41), np.linspace(block.y0, block.y1, 41))
    return peak if float(block.height(x, y).max()) - peak > _CAP_DROP else None


class _Fit:
    """So bao trên của các khối với các mặt đã có cốt thật, trên một lưới điểm `_GRID`."""

    def __init__(self, planes: Sequence[Plane]) -> None:
        """Lấy điểm lưới trong phần nhìn thấy của từng mặt cùng cao độ mặt đó."""
        xs, ys, zs = [np.empty(0)], [np.empty(0)], [np.empty(0)]
        for plane in planes:
            x0, y0, x1, y1 = plane.shape.bounds
            x, y = np.meshgrid(np.arange(x0 + _GRID / 2, x1, _GRID), np.arange(y0 + _GRID / 2, y1, _GRID))
            inside = contains_xy(plane.shape, x, y) & plane.level
            xs.append(x[inside])
            ys.append(y[inside])
            zs.append(plane.top - plane.tan * (x[inside] * plane.down[0] + y[inside] * plane.down[1]))
        self._x, self._y, self._z = np.concatenate(xs), np.concatenate(ys), np.concatenate(zs)

    def score(self, blocks: Sequence[Block]) -> float:
        """Phần diện tích mặt mái được dựng lại đúng (lệch ≤ `_FIT_Z`); không có mặt nào → 0."""
        if not blocks or not self._z.size:
            return 0.0
        top = np.max([block.height(self._x, self._y) for block in blocks], axis=0)
        return float((np.abs(top - self._z) <= _FIT_Z).mean())


def _pruned(blocks: Sequence[Block], fit: _Fit) -> list[Block]:
    """Bỏ khối thừa: bỏ đi mà điểm tự kiểm không giảm (khối lặp do mặt bị nét khác chẻ, mảnh cửa mái), nhỏ xét trước."""
    kept = list(blocks)
    for block in sorted(blocks, key=lambda block: (block.x1 - block.x0) * (block.y1 - block.y0)):
        rest = [other for other in kept if other is not block]
        if fit.score(rest) >= fit.score(kept) - _PRUNE:
            kept = rest
    return kept


def roof_blocks(
    faces: Sequence[Face], texts: Sequence[RoofText], mm: float, marks: HouseMarks = NO_MARKS
) -> tuple[list[Block], float]:
    """Các khối mái dốc của một tờ mái và điểm tự kiểm (`_Fit.score`); `mm` là mm mỗi px của tờ, `marks` là số
    ghi ở mặt đứng, mặt cắt. Không có mặt dốc nào → danh sách rỗng."""
    planes, edges = roof_planes(faces, texts, mm, marks)
    slabs, home = _slabs(planes)
    links = _links(slabs, home, edges)
    groups = _groups(slabs, links)
    counts = [k for group in groups for k in group]
    shared = {k for k in counts if counts.count(k) > 1}
    blocks = []
    for group in groups:
        shape = unary_union([slabs[k].shape for k in group])
        x0, y0, x1, y1 = shape.bounds
        if any(slabs[k].plane.tan <= 0 for k in group) or (
            shape.area < _MIN_AREA or min(x1 - x0, y1 - y0) < _MIN_WIDTH
        ):
            continue
        blocks.append(_block(group, slabs, links, edges, shared))
    fit = _Fit(planes)
    kept = _pruned([block for block in blocks if block.level], fit)
    return [*kept, *(block for block in blocks if not block.level)], fit.score(kept)
