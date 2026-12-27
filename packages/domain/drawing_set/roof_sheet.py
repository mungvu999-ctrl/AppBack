"""Khối mái đọc trên tờ mặt bằng mái → khối mái của từng tầng, theo toạ độ và sàn của tầng đó (MAI-01).

Đầu vào là `machine.roofLines.sheet` của hình mái (`packages.vision.roofs.sheet`): khối mái và lưới trục theo mm tờ,
cùng lưới trục (tỉ lệ trang) của mọi hình mặt bằng. Tờ mái và mặt bằng vẽ chung một lưới trục nên khớp hai lưới cho đúng
độ dời; độ dời ấy đo thẳng tờ mái → từng tầng, không qua chồng tầng.

Khối thuộc tầng nào theo **cao độ mép mái**, không theo tên phòng: tầng cao nhất có sàn thấp hơn mép mái ít nhất
`_ABOVE_FLOOR` mm. Tờ mái không ghi cốt cho khối (`level` sai) thì khối thuộc tầng ngay dưới tầng mang mái chính, đỉnh
ngang đỉnh tường.

Hàm thuần; không đọc được hay không khớp được trục → không khối nào, và tầng gọi dựng mái theo đường bao phòng như cũ.
"""

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Final, Literal, NamedTuple

from pydantic import ConfigDict, Field, ValidationError

from packages.domain.spatial.model import DomainModel
from packages.domain.spatial.roof_blocks import RoofBlock, RoofSide, block_surface_mm

__all__ = ["PlanFrame", "RoofSheet", "SheetCheck", "SheetFloors", "axis_shift", "check_sheets", "sheet_blocks"]

type Way = tuple[Literal[-1, 0, 1], Literal[-1, 0, 1]]
type Bounds = tuple[float, float, float, float]

_MIN_FIT: Final = 0.8
"""Điểm tự kiểm thấp hơn (khối dựng lại không giải thích được các mặt nhìn thấy) thì không dùng tờ mái. Thấp nhất gặp ở
tờ đọc đúng là 0,85 (23 tờ)."""
_AXIS_TOL_MM: Final = 25.0
_MIN_AXES: Final = 2
_ONE_AXIS_MM: Final = 300.0
_AXIS_SHARE: Final = 0.5
_MAX_AXIS_PAIRS: Final = 60 * 60
"""Trần số cặp trục của `axis_shift` (NO-1125): việc tăng theo bình phương số cặp và chạy trong giao dịch. Tờ thật nhiều
nhất 43 trục mỗi bên; nhiều hơn 60 là nét gạch bị đọc nhầm thành trục."""
_ABOVE_FLOOR: Final = 1000.0
_STEEP_BELOW: Final = 1500.0
_STEEP: Final = math.tan(math.radians(50.0))
"""Sườn Mansard và mái nhà chữ A (> 50°) ôm lấy tường tầng áp mái: mép nó nằm quanh sàn tầng ấy chứ không trên đỉnh
tường."""
_RAISED: Final = 1000.0
"""Mép mái cao hơn đỉnh tường chừng này là khối nổi trên mái bằng (mái nâng lấy sáng), cần tường đỡ."""
_TIER_GAP: Final = 300.0
_TIER_INSET: Final = 600.0
"""shortcut: tường đỡ khối nổi (cổ lầu, mái nâng) lùi vào 600 mm so với mép mái; nét tường khuất trên tờ mái chưa
đọc."""
_OVERHANG_MAX: Final = 1500.0
_COVERED: Final = 0.5
_MINOR: Final = 0.05
"""Khối nhỏ hơn 5 % diện tích mái (mái che cửa, diềm) chưa chắc cao độ thì không hỏi người duyệt."""


class _Block(DomainModel):
    """Một khối trong JSON: `[x0, y0, x1, y1]` mm tờ, các mặt `[dx, dy, độ, cốt mép mm]`."""

    box: tuple[float, float, float, float]
    sides: tuple[tuple[Literal[-1, 0, 1], Literal[-1, 0, 1], float, float], ...] = Field(min_length=1, max_length=4)
    cap: float | None
    level: bool
    doubts: tuple[str, ...] = ()

    @property
    def area(self) -> float:
        """Diện tích mặt bằng (mm²)."""
        return (self.box[2] - self.box[0]) * (self.box[3] - self.box[1])


class _Axes(DomainModel):
    """Trục đứng (`x`) và ngang (`y`)."""

    x: tuple[float, ...]
    y: tuple[float, ...]


class _Plan(_Axes):
    """Lưới trục của một hình mặt bằng, tỉ lệ trang; `size` = khổ ảnh trang (px)."""

    file_id: str
    page: int
    crop: tuple[float, float, float, float]
    size: tuple[int, int]


class RoofSheet(DomainModel):
    """`machine.roofLines.sheet` có `status: ok`; khoá lạ bị bỏ qua (mã mới hơn có thể thêm)."""

    model_config = ConfigDict(extra="ignore")

    status: Literal["ok"]
    fit: float
    axes: _Axes
    blocks: tuple[_Block, ...]
    plans: tuple[_Plan, ...] = ()


class PlanFrame(NamedTuple):
    """Hệ toạ độ lớp của một tầng: hình mặt bằng nguồn (trang, khung theo tỉ lệ trang), mm mỗi px của lớp, và khung bao
    tường của lớp (mm)."""

    file_id: str
    page: int
    crop: tuple[float, float, float, float]
    mm_per_px: float
    walls: Bounds


@dataclass(frozen=True, slots=True)
class SheetFloors:
    """Các tầng của nhà theo bản đóng băng: cốt sàn (mm) theo mã hình, và mã tầng mang mái chính trên cùng."""

    elevations: Mapping[str, float]
    main_ref: str

    def owner(self, eave_mm: float, steep: bool) -> str:
        """Tầng mang khối có mép mái ở `eave_mm`; không tầng nào thấp hơn thì tầng thấp nhất."""
        top = self.elevations[self.main_ref]
        refs = sorted((z, ref) for ref, z in self.elevations.items() if z <= top)
        margin = -_STEEP_BELOW if steep else _ABOVE_FLOOR
        return next((ref for z, ref in reversed(refs) if z + margin <= eave_mm), refs[0][1])

    def below_main(self) -> str:
        """Tầng ngay dưới tầng mang mái chính (nhà một tầng: chính nó)."""
        top = self.elevations[self.main_ref]
        lower = [(z, ref) for ref, z in self.elevations.items() if z < top]
        return max(lower)[1] if lower else self.main_ref


class SheetCheck(NamedTuple):
    """Điều màn duyệt cần biết về các khối mái đọc trên tờ mái (luật M-21): những điều chưa chắc, và cốt mép thấp nhất
    của khối lớn nhất (`None` khi chưa có cốt hay khối là sườn dốc ôm tường tầng áp mái)."""

    doubts: tuple[str, ...]
    eave_mm: float | None


def check_sheets(raws: Sequence[object]) -> SheetCheck | None:
    """Kiểm mọi `machine.roofLines.sheet` của bộ. Không tờ nào ra khối → `("unread",)`; không tờ nào được đọc (bộ phân
    tích trước MAI-01) → `None`. Tờ sai dạng coi như không ra khối: lúc ráp nó cũng bị bỏ."""
    sheets: list[RoofSheet] = []
    for raw in raws:
        try:
            sheets.append(RoofSheet.model_validate(raw))
        except ValidationError:
            continue
    blocks = [block for sheet in sheets if sheet.fit >= _MIN_FIT for block in sheet.blocks]
    if not blocks:
        return SheetCheck(("shape" if sheets else "unread",), None) if raws else None
    total = sum(block.area for block in blocks)
    doubts = {doubt for block in blocks if block.area >= _MINOR * total for doubt in block.doubts}
    main = max(blocks, key=lambda block: block.area)
    steep = any(math.tan(math.radians(side[2])) > _STEEP for side in main.sides)
    return SheetCheck(tuple(sorted(doubts)), None if steep or not main.level else min(side[3] for side in main.sides))


def _axes_count(lines: Sequence[float]) -> int:
    """Số trục thật trong các đường: đường cách nhau dưới `_ONE_AXIS_MM` là một trục cùng hai mép tường quanh nó."""
    return sum(1 for a, b in pairwise(sorted(lines)) if b - a > _ONE_AXIS_MM) + bool(lines)


def axis_shift(roof: Sequence[float], plan: Sequence[float], near: float) -> float | None:
    """Độ dời (cộng vào toạ độ tờ mái để ra toạ độ mặt bằng, mm) khớp được nhiều trục nhất; hoà thì lấy độ dời gần
    `near` (nhà có các bước trục bằng nhau khớp được ở nhiều vị trí). Khớp dưới hai trục hay dưới nửa số trục →
    `None`, trừ khi tờ mái chỉ thấy một trục và trục ấy khớp ngay cạnh `near`. Quá `_MAX_AXIS_PAIRS` cặp → `None`."""
    if len(roof) * len(plan) > _MAX_AXIS_PAIRS:
        return None
    best: tuple[int, float, float] | None = None
    for first in roof:
        for second in plan:
            pairs = [(a, b - a) for a in roof for b in plan if abs(b - a - (second - first)) < _AXIS_TOL_MM]
            shift = statistics.fmean(gap for _, gap in pairs)
            candidate = (_axes_count([a for a, _ in pairs]), -abs(shift - near), shift)
            best = candidate if best is None else max(best, candidate)
    if best is not None and _axes_count(roof) == 1 and -best[1] <= _ONE_AXIS_MM:
        return best[2]
    enough = max(_MIN_AXES, _AXIS_SHARE * min(_axes_count(roof), _axes_count(plan)))
    return None if best is None or best[0] < enough else best[2]


def _plan_of(sheet: RoofSheet, frame: PlanFrame) -> _Plan | None:
    """Lưới trục của đúng hình mặt bằng nguồn: cùng trang, tâm khung lúc đọc nằm trong khung hiện tại (người duyệt có
    thể đã chỉnh khung sau lúc đọc)."""
    x, y, width, height = frame.crop
    for plan in sheet.plans:
        cx, cy = plan.crop[0] + plan.crop[2] / 2, plan.crop[1] + plan.crop[3] / 2
        if (plan.file_id, plan.page) == (frame.file_id, frame.page) and x <= cx <= x + width and y <= cy <= y + height:
            return plan
    return None


def _shift(sheet: RoofSheet, frame: PlanFrame) -> tuple[float, float] | None:
    """Độ dời tờ mái → lớp của tầng (mm) theo từng trục; không khớp được một trong hai → `None`."""
    plan = _plan_of(sheet, frame)
    if plan is None:
        return None
    out: list[float] = []
    for k, (roof, ratios) in enumerate(((sheet.axes.x, plan.x), (sheet.axes.y, plan.y))):
        size = plan.size[k]
        lines = [(ratio * size - int(frame.crop[k] * size)) * frame.mm_per_px for ratio in ratios]
        low, high = min(b.box[k] for b in sheet.blocks), max(b.box[k + 2] for b in sheet.blocks)
        near = (frame.walls[k] + frame.walls[k + 2]) / 2 - (low + high) / 2
        moved = axis_shift(roof, lines, near)
        if moved is None:
            return None
        out.append(moved)
    return out[0], out[1]


def _placed(block: _Block, shift: tuple[float, float], lift: float) -> RoofBlock:
    """Khối JSON theo toạ độ lớp của tầng, cao độ cộng `lift`."""
    x0, y0, x1, y1 = block.box
    return RoofBlock(
        x0 + shift[0],
        y0 + shift[1],
        x1 + shift[0],
        y1 + shift[1],
        {(dx, dy): RoofSide(math.tan(math.radians(deg)), eave + lift) for dx, dy, deg, eave in block.sides},
        None if block.cap is None else block.cap + lift,
    )


def _peak(block: RoofBlock) -> float:
    """Cao độ cao nhất của mặt khối (xét các góc, tâm, giữa cạnh: đỉnh của khối chữ nhật luôn ở một trong các điểm này
    hay trên nóc đi qua chúng)."""
    xs = (block.x0_mm, (block.x0_mm + block.x1_mm) / 2, block.x1_mm)
    ys = (block.y0_mm, (block.y0_mm + block.y1_mm) / 2, block.y1_mm)
    return max(z for x in xs for y in ys if (z := block_surface_mm(block, (x, y))) is not None)


def _overlap(block: RoofBlock, others: Sequence[RoofBlock]) -> float:
    """Phần diện tích của khối bị một khối khác phủ nhiều nhất."""
    area = (block.x1_mm - block.x0_mm) * (block.y1_mm - block.y0_mm)
    shared = [
        max(0.0, min(block.x1_mm, o.x1_mm) - max(block.x0_mm, o.x0_mm))
        * max(0.0, min(block.y1_mm, o.y1_mm) - max(block.y0_mm, o.y0_mm))
        for o in others
    ]
    return max(shared, default=0.0) / area if area > 0 else 1.0


def _wraps(block: _Block, blocks: Sequence[_Block]) -> bool:
    """Khối ôm tầng áp mái: mọi mặt dốc hơn `_STEEP`, hay mái phụ cùng cao độ mép gắn vào một khối như thế."""

    def steep(of: _Block) -> bool:
        """Mọi mặt dốc hơn `_STEEP`."""
        return all(math.tan(math.radians(side[2])) > _STEEP for side in of.sides)

    def joined(other: _Block) -> bool:
        """Hai khối chạm nhau và mép ngang nhau."""
        (x0, y0, x1, y1), (u0, v0, u1, v1) = block.box, other.box
        level = abs(min(s[3] for s in block.sides) - min(s[3] for s in other.sides)) <= _TIER_GAP
        return level and min(x1, u1) >= max(x0, u0) and min(y1, v1) >= max(y0, v0)

    return steep(block) or any(steep(other) and joined(other) for other in blocks)


def _supported(block: RoofBlock, others: Sequence[RoofBlock], walls: Bounds, wall_top: float) -> RoofBlock:
    """Khối kèm độ đua và tường đỡ.

    Khối nổi (mép cao hơn mặt mái khác nằm dưới nó, hay cao hơn hẳn đỉnh tường) có tường đỡ từ mặt dưới lên. Khối thường
    có độ đua bằng quãng nhỏ nhất từ mép mái tới tường ở các phía gần tường, để tường hồi đứng trên tường nhà.
    """
    corners = [(x, y) for x in (block.x0_mm, block.x1_mm) for y in (block.y0_mm, block.y1_mm)]
    for other in others:
        under = [z for corner in corners if (z := block_surface_mm(other, corner)) is not None]
        if other is not block and len(under) == len(corners) and block.eave_mm - min(under) > _TIER_GAP:
            return replace(block, wall_mm=block.eave_mm - min(under), overhang_mm=_TIER_INSET)
    if block.eave_mm - wall_top > _RAISED:
        return replace(block, wall_mm=block.eave_mm - wall_top, overhang_mm=_TIER_INSET)
    gaps = (walls[0] - block.x0_mm, walls[1] - block.y0_mm, block.x1_mm - walls[2], block.y1_mm - walls[3])
    near = [gap for gap in gaps if 0 < gap <= _OVERHANG_MAX]
    return replace(block, overhang_mm=min(near)) if len(near) > 1 else block


def sheet_blocks(
    sheets: Sequence[RoofSheet], frame: PlanFrame, ref: str, floors: SheetFloors, wall_top_mm: float
) -> list[RoofBlock]:
    """Các khối mái thuộc tầng `ref`, theo toạ độ lớp và sàn của tầng; rỗng khi không tờ nào dùng được cho tầng này.

    `wall_top_mm`: chiều cao tầng. Nhiều tờ mái: tờ có diện tích khối lớn nhất trước, tờ sau chỉ thêm khối chưa bị phủ.
    """
    own = floors.elevations.get(ref)
    if own is None:
        return []
    out: list[RoofBlock] = []

    def size(sheet: RoofSheet) -> float:
        """Tổng diện tích khối của tờ."""
        return sum((b.box[2] - b.box[0]) * (b.box[3] - b.box[1]) for b in sheet.blocks)

    for sheet in sorted(sheets, key=size, reverse=True):
        shift = _shift(sheet, frame) if sheet.fit >= _MIN_FIT else None
        if shift is None:
            continue
        leveled = [b for b in sheet.blocks if b.level]
        found = [
            _placed(b, shift, -own)
            for b in leveled
            if floors.owner(min(s[3] for s in b.sides), _wraps(b, leveled)) == ref
        ]
        if ref == floors.below_main():
            above = [_placed(b, shift, 0.0) for b in leveled]
            for loose in (_placed(b, shift, 0.0) for b in sheet.blocks if not b.level):
                if _overlap(loose, above) < _COVERED:
                    found.append(loose.lifted(wall_top_mm - _peak(loose)))
        out += [block for block in found if _overlap(block, out) < _COVERED] if out else found
    return [_supported(block, out, frame.walls, wall_top_mm) for block in out]
