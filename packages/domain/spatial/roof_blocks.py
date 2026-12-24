"""Các khối mái đọc trên tờ mái → node Pascal `roof` + `roof-segment` (MAI-01).

Mỗi khối có dạng, độ dốc, cao độ riêng: một node `roof` chứa nhiều `roof-segment`, mỗi mảnh một `roofType`, `pitch`,
`rotation`, `position` (Pascal hợp hình các mảnh chồng nhau, mặt cao nhất lộ ra). Khối ra mảnh nào:

- hai mặt đối nhau cùng dốc, cùng mép → một `gable`; bốn mặt như nhau → một `hip`;
- một mặt → một `shed`;
- còn lại (mái lệch, bốn mái hai độ dốc, mái phụ ba mặt đâm vào mái chính, Mansard đỉnh phẳng) → mỗi mặt một `shed` phủ
  đúng vùng mặt ấy là mặt thấp nhất, góc vát bằng `trim` của Pascal; mặt bằng cắt đỉnh là một mảnh `flat`.

Toạ độ mặt bằng tầng (mm, y xuống dưới như `x, z` của Pascal), cao độ so với sàn tầng mang mái.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from pydantic import JsonValue

from packages.domain.spatial.roof_build import (
    FLAT_PITCH_DEG,
    MAX_PITCH_DEG,
    RoofForm,
    head_node,
    segment_node,
)

__all__ = ["RoofBlock", "RoofSide", "block_nodes", "block_surface_mm"]

type Way = tuple[int, int]
type XY = tuple[float, float]

_SIDES: Final = 4
_SAME_TAN: Final = 0.01
_SAME_MM: Final = 30.0
_MIN_PIECE_MM: Final = 150.0
"""Mảnh hẹp hơn mức này là sai số đọc, không dựng."""
_TRIM_SPAN_MM: Final = 100.0  # `MIN_ROOF_SEGMENT_TRIM_SPAN` của Pascal
_SEGMENTS_MAX: Final = 32  # `ROOF_NODES_MAX` trừ node `roof`
_CORNERS: Final = {(-1, -1): "backLeft", (1, -1): "backRight", (-1, 1): "frontLeft", (1, 1): "frontRight"}


@dataclass(frozen=True, slots=True)
class RoofSide:
    """Mặt dốc ở một phía khối: `tan` dốc và cao độ mép mái."""

    tan: float
    eave_mm: float


@dataclass(frozen=True, slots=True)
class RoofBlock:
    """Một khối mái chữ nhật thẳng trục. `sides` theo hướng nước chảy; không mặt nào = tấm mái bằng ở `cap_mm`.

    `cap_mm`: mặt bằng cắt đỉnh (Mansard). `overhang_mm`: độ đua đã nằm **trong** chữ nhật, chỉ để đặt tường hồi lùi
    vào. `wall_mm`: tường đỡ cao chừng này dưới khối (khối nổi trên mái khác), 0 khi khối nằm trên tường của tầng.
    """

    x0_mm: float
    y0_mm: float
    x1_mm: float
    y1_mm: float
    sides: Mapping[Way, RoofSide]
    cap_mm: float | None = None
    overhang_mm: float = 0.0
    wall_mm: float = 0.0

    def edge(self, way: Way) -> float:
        """Vị trí mép phía `way`, đo theo `điểm · way`."""
        return {(1, 0): self.x1_mm, (-1, 0): -self.x0_mm, (0, 1): self.y1_mm, (0, -1): -self.y0_mm}[way]

    def lifted(self, delta_mm: float) -> "RoofBlock":
        """Khối dời lên `delta_mm`."""
        sides = {way: RoofSide(side.tan, side.eave_mm + delta_mm) for way, side in self.sides.items()}
        return replace(self, sides=sides, cap_mm=None if self.cap_mm is None else self.cap_mm + delta_mm)

    @property
    def corners(self) -> list[XY]:
        """Bốn góc theo vòng."""
        x0, y0, x1, y1 = self.x0_mm, self.y0_mm, self.x1_mm, self.y1_mm
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    @property
    def eave_mm(self) -> float:
        """Mép mái thấp nhất của khối (tấm bằng: cao độ tấm)."""
        return min((side.eave_mm for side in self.sides.values()), default=self.cap_mm or 0.0)


def _height(block: RoofBlock, way: Way, point: XY) -> float:
    """Cao độ mặt phẳng phía `way` tại `point`."""
    side = block.sides[way]
    return side.eave_mm + side.tan * (block.edge(way) - point[0] * way[0] - point[1] * way[1])


def block_surface_mm(block: RoofBlock, point: XY) -> float | None:
    """Cao độ mặt khối tại `point`; ngoài chữ nhật → `None`."""
    if not (block.x0_mm <= point[0] <= block.x1_mm and block.y0_mm <= point[1] <= block.y1_mm):
        return None
    heights = [_height(block, way, point) for way in block.sides]
    return min([*heights, *([] if block.cap_mm is None else [block.cap_mm])])


def _clip(polygon: Sequence[XY], values: Sequence[float]) -> list[tuple[XY, int]]:
    """Phần đa giác lồi có giá trị (tuyến tính, cho sẵn ở từng đỉnh) ≥ 0; số kèm đỉnh là chỉ số đỉnh gốc hay -1."""
    out: list[tuple[XY, int]] = []
    for k, (point, value) in enumerate(zip(polygon, values, strict=True)):
        before, last = polygon[k - 1], values[k - 1]
        if (value >= 0) != (last >= 0):
            t = last / (last - value)
            out.append(((before[0] + t * (point[0] - before[0]), before[1] + t * (point[1] - before[1])), -1))
        if value >= 0:
            out.append((point, k))
    return out


def _region(block: RoofBlock, way: Way | None) -> list[XY]:
    """Vùng chữ nhật nơi mặt `way` là mặt thấp nhất; `None` là vùng mặt bằng cắt đỉnh."""
    polygon = block.corners

    def height(of: Way | None, point: XY) -> float:
        """Cao độ một mặt, `None` là mặt bằng cắt đỉnh."""
        return (block.cap_mm or 0.0) if of is None else _height(block, of, point)

    rivals: list[Way | None] = [*block.sides, *([] if block.cap_mm is None else [None])]
    for rival in rivals:
        if rival != way and polygon:
            polygon = [p for p, _ in _clip(polygon, [height(rival, p) - height(way, p) for p in polygon])]
    return polygon


def _trims(local: Sequence[XY], half: XY, inset: float) -> dict[str, JsonValue]:
    """`trim` bốn góc của mảnh có vùng `local` (tâm mảnh là gốc, `half` = nửa bề của khung bao): mỗi góc khung nằm ngoài
    vùng được vát theo cạnh xiên của vùng (mỗi góc nhiều nhất một cạnh xiên vì mọi mặt kia đều thẳng trục)."""
    trim: dict[str, JsonValue] = {}
    limit = (2 * (half[0] - inset) - _TRIM_SPAN_MM, 2 * (half[1] - inset) - _TRIM_SPAN_MM)
    for (sx, sz), name in _CORNERS.items():
        on_z = [abs(half[0] * sx - x) for x, z in local if abs(z - half[1] * sz) < 1]
        on_x = [abs(half[1] * sz - z) for x, z in local if abs(x - half[0] * sx) < 1]
        cut_x, cut_z = min(on_z), min(on_x)
        if min(cut_x, cut_z) < 1:
            continue
        left = 1 - inset / cut_x - inset / cut_z  # chân mảnh lùi vào `inset` mỗi phía so với khung bao
        if left > 0:
            for axis, cut, most in (("X", cut_x * left, limit[0]), ("Z", cut_z * left, limit[1])):
                trim[f"{name}{axis}"] = round(max(0.0, min(cut, most)) / 1000, 6)
    return trim


class _Pieces:
    """Gom các mảnh của mọi khối, đánh số id và đặt tâm so với node `roof`."""

    def __init__(self, roof_id: str, origin: tuple[float, float, float], thickness_mm: float) -> None:
        """`origin`: gốc `(x, cao, z)` của node `roof`; `thickness_mm`: bề dày tường hồi."""
        self.roof_id, self.origin, self.thickness = roof_id, origin, thickness_mm
        self.nodes: list[dict[str, JsonValue]] = []

    def add(
        self,
        block: RoofBlock,
        way: Way,
        box: tuple[float, float, float, float],
        form: RoofForm,
        tan: float,
        eave: float,
        extra: Mapping[str, JsonValue] | None = None,
    ) -> None:
        """Một mảnh phủ `box` (x0, y0, x1, y1), chiều sâu theo `way`, mép thấp ở `eave`.

        Pascal đặt `width`/`depth` ở tim tường và cho tấm mái chìa thêm nửa bề dày tường cộng `overhang`, nên chân mảnh
        lùi vào đúng phần chìa ấy và cao lên theo dốc: mép tấm mái rơi đúng `box`.
        """
        ov = max(block.overhang_mm, self.thickness / 2)
        x0, y0, x1, y1 = box
        across, along = (y1 - y0, x1 - x0) if way[0] else (x1 - x0, y1 - y0)
        ov = min(ov, across / 4, along / 4)
        foot = eave + ov * tan
        wall = block.wall_mm + ov * tan if block.wall_mm > 0 else 0.0
        slope_cos = 1 / math.hypot(1.0, tan)
        self.nodes.append(
            segment_node(
                f"rseg_{self.roof_id}_{len(self.nodes)}",
                form,
                at_mm=((x0 + x1) / 2 - self.origin[0], foot - wall - self.origin[1], (y0 + y1) / 2 - self.origin[2]),
                size_mm=(across - 2 * ov, along - 2 * ov),
                rotation=math.atan2(way[0], way[1]) + 0.0,
                pitch_deg=FLAT_PITCH_DEG if form == "flat" else round(math.degrees(math.atan(tan)), 3),
                wall_thickness_mm=self.thickness,
                overhang_mm=max(0.0, ov - self.thickness / 2) / slope_cos,
                wall_height_mm=wall,
            )
            | dict(extra or {})
        )

    def plate(self, block: RoofBlock, polygon: Sequence[XY], z: float) -> None:
        """Mảnh `flat` phủ khung bao của `polygon` ở cao độ `z`."""
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        if min(max(xs) - min(xs), max(ys) - min(ys)) >= _MIN_PIECE_MM:
            self.add(block, (0, 1), (min(xs), min(ys), max(xs), max(ys)), "flat", 0.0, z)

    def face(self, block: RoofBlock, way: Way) -> None:
        """Mảnh `shed` của mặt `way`, phủ đúng vùng mặt ấy lộ ra trong khối."""
        polygon = _region(block, way)
        if len(polygon) < 3:
            return
        side = block.sides[way]
        cross = (way[1], -way[0])  # trục x cục bộ của mảnh sau khi quay
        local = [(p[0] * cross[0] + p[1] * cross[1], p[0] * way[0] + p[1] * way[1]) for p in polygon]
        low, high = (
            (min(p[0] for p in local), min(p[1] for p in local)),
            (
                max(p[0] for p in local),
                max(p[1] for p in local),
            ),
        )
        half = ((high[0] - low[0]) / 2, (high[1] - low[1]) / 2)
        if min(half) * 2 < _MIN_PIECE_MM:
            return
        mid = ((high[0] + low[0]) / 2, (high[1] + low[1]) / 2)
        trim = _trims([(x - mid[0], z - mid[1]) for x, z in local], half, self.thickness / 2)
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        eave = side.eave_mm + side.tan * (block.edge(way) - high[1])
        # mảnh vát góc không dựng tường; mái lệch hai dốc và mái một dốc thì cần tường hồi, mà Pascal bỏ tường `shed`
        # khi mái có nhiều mảnh trừ khi ghi rõ.
        extra: dict[str, JsonValue] = {"trim": trim} if trim else {"wallShell": "include"}
        flush = replace(block, overhang_mm=0.0) if trim else block
        self.add(flush, way, (min(xs), min(ys), max(xs), max(ys)), "shed", side.tan, eave, extra)


def _alike(sides: Sequence[RoofSide]) -> bool:
    """Mọi mặt cùng độ dốc và cùng cao độ mép."""
    first = sides[0]
    return all(
        abs(side.tan - first.tan) <= _SAME_TAN * first.tan and abs(side.eave_mm - first.eave_mm) <= _SAME_MM
        for side in sides
    )


def _add_block(pieces: _Pieces, block: RoofBlock) -> None:
    """Các mảnh của một khối (xem docstring module)."""
    ways, sides = list(block.sides), list(block.sides.values())
    box = (block.x0_mm, block.y0_mm, block.x1_mm, block.y1_mm)
    if not sides:
        pieces.plate(block, block.corners, block.cap_mm or 0.0)
        return
    opposite = len(ways) == 2 and ways[0] == (-ways[1][0], -ways[1][1])
    if _alike(sides) and block.cap_mm is None and (opposite or len(ways) == _SIDES):
        pieces.add(block, ways[0], box, "gable" if opposite else "hip", sides[0].tan, sides[0].eave_mm)
        return
    for way in ways:
        pieces.face(block, way)
    if block.cap_mm is not None and len(top := _region(block, None)) >= 3:
        pieces.plate(replace(block, overhang_mm=0.0), top, block.cap_mm)


def block_nodes(
    blocks: Sequence[RoofBlock], *, roof_id: str, wall_thickness_mm: float
) -> tuple[dict[str, JsonValue], ...]:
    """Phần tử của `Roof.nodes` cho các khối mái: node `roof` ở giữa các khối, ngang mép mái thấp nhất, rồi các mảnh.

    Ném `ValueError` khi không dựng được bằng hình Pascal: không khối nào, kích thước hay độ dốc ngoài dải, hay quá
    `_SEGMENTS_MAX` mảnh.
    """
    if not blocks:
        raise ValueError("mái phải có ít nhất một khối")
    for block in blocks:
        numbers = (block.x0_mm, block.y0_mm, block.x1_mm, block.y1_mm, block.eave_mm, block.overhang_mm, block.wall_mm)
        steep = [math.degrees(math.atan(side.tan)) for side in block.sides.values()]
        if not all(map(math.isfinite, numbers)) or not all(0 < degrees < MAX_PITCH_DEG for degrees in steep):
            raise ValueError("khối mái có số không hữu hạn hay độ dốc ngoài dải")
        if min(block.x1_mm - block.x0_mm, block.y1_mm - block.y0_mm) < _MIN_PIECE_MM:
            raise ValueError("khối mái quá hẹp")
        if not block.sides and block.cap_mm is None:
            raise ValueError("tấm mái bằng thiếu cao độ")
    origin = (
        (min(b.x0_mm for b in blocks) + max(b.x1_mm for b in blocks)) / 2,
        min(b.eave_mm for b in blocks),
        (min(b.y0_mm for b in blocks) + max(b.y1_mm for b in blocks)) / 2,
    )
    pieces = _Pieces(roof_id, origin, wall_thickness_mm)
    for block in blocks:
        _add_block(pieces, block)
    if not 0 < len(pieces.nodes) <= _SEGMENTS_MAX:
        raise ValueError(f"mái cần {len(pieces.nodes)} mảnh, trần là {_SEGMENTS_MAX}")
    return (head_node(roof_id, origin), *pieces.nodes)
