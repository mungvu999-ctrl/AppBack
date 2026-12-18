"""Model trên dây của đề xuất ngôi nhà cho một bộ hồ sơ (NHA-06a; camelCase, trường tuỳ chọn **vắng**, W2).

Phần tầng tái dùng `FloorProposalOut` của N52 (`floorId` ở đây là mã hình của bộ). Mái, mâu thuẫn và vi phạm đi
nguyên hình dạng của miền (`packages.domain.drawing_set.building`): mỗi trường mái là một `Measured` có nguồn, độ tin
và các hình nó được đọc ra. FE viết câu tiếng Việt theo `code` của vi phạm. Chưa có quyết định của người duyệt trên
dây: lát NHA-06b thêm khi N59 biết lưu chúng. Kết quả chồng tầng (NHA-11b) chỉ ra phần FE cần để căn tầng trên.
Kết quả ráp mái chính và mái tầng thấp (NHA-34) chỉ ra mã kết quả và mã luật, không ra phần nội bộ (dấu vân, bộ ba).
"""

from collections.abc import Mapping
from typing import Any, Final, Literal

from apps.api.core.wire import WireModel
from apps.api.drawing_sets.schemas import FloorProposalOut, house_proposal_out
from packages.domain.drawing_set import HouseProposal
from packages.domain.drawing_set.assembly import AssemblyCode, FloorAssembly, LowerRoof
from packages.domain.drawing_set.building import BuildingProposal, Source
from packages.domain.drawing_set.decisions import Decisions, hit_key
from packages.domain.drawing_set.stacking import FloorStack

type BuildingSource = Source
type RuleLevel = Literal["error", "warning", "hint"]
type ConflictField = Literal["elevationMm", "pitchDeg"]


class MeasuredOut(WireModel):
    """Một giá trị kèm độ tin, nguồn và các hình nó được đọc ra. Số mm là số nguyên; số thực chỉ dùng cho độ dốc."""

    value: int | float | str
    confidence: float
    source: BuildingSource
    view_ids: list[str]


class RoofSpecOut(WireModel):
    """Mái đề xuất cho tầng có hình đại diện `levelRef`; cốt diềm vắng khi tầng chưa có cốt, độ dốc phần trên vắng trừ
    mái Mansard (`pitchDeg` của Mansard là sườn dưới)."""

    level_ref: str
    form: MeasuredOut
    pitch_deg: MeasuredOut
    upper_pitch_deg: MeasuredOut | None = None
    quarter_turns: MeasuredOut
    eave_elevation_mm: MeasuredOut | None = None
    overhang_mm: MeasuredOut
    ridge_elevation_mm: MeasuredOut | None = None
    parapet_mm: MeasuredOut | None = None
    material: MeasuredOut | None = None


class ConflictOut(WireModel):
    """Hai nguồn của một trường lệch quá dung sai; `chosenSource` vắng = người duyệt chưa chọn."""

    key: str
    field: ConflictField
    candidates: list[MeasuredOut]
    chosen_source: BuildingSource | None = None


class RuleHitOut(WireModel):
    """Một vi phạm luật ghép: mã (`T-01`…, `M-02`…), mức, các hình liên quan và số liệu để FE viết câu.

    `key` là khoá để đánh dấu "Đã xem": FE gửi lại nguyên văn trong `building.seen` của N59, không tự ghép.
    """

    key: str
    code: str
    level: RuleLevel
    floor_refs: list[str]
    values: list[int | float | str]


class LevelSpecOut(WireModel):
    """Cốt và chiều cao đang hiệu lực của hình mặt bằng `levelRef` (số người duyệt nhập > nguồn đã chọn > máy)."""

    level_ref: str
    elevation_mm: MeasuredOut | None = None
    height_mm: MeasuredOut | None = None


class BuildingProposalOut(WireModel):
    """Đề xuất cho cả nhà, đã tính kèm quyết định của người duyệt: hệ đơn vị, tầng (giá trị máy), giá trị đang hiệu
    lực của từng tầng, mái, mâu thuẫn, vi phạm."""

    unit_system: MeasuredOut
    floors: list[FloorProposalOut]
    levels: list[LevelSpecOut]
    roofs: list[RoofSpecOut]
    conflicts: list[ConflictOut]
    violations: list[RuleHitOut]


class LevelDecisionOut(WireModel):
    """Số người duyệt đã nhập cho tầng của hình `levelRef` (trường không nhập thì vắng)."""

    level_ref: str
    elevation_mm: int | None = None
    height_mm: int | None = None


class RoofDecisionOut(WireModel):
    """Số người duyệt đã nhập cho mái của tầng `levelRef`; `skip` = "không dựng mái"."""

    level_ref: str
    skip: bool
    form: str | None = None
    pitch_deg: float | None = None
    upper_pitch_deg: float | None = None
    quarter_turns: int | None = None
    eave_elevation_mm: int | None = None
    ridge_elevation_mm: int | None = None
    overhang_mm: int | None = None
    parapet_mm: int | None = None
    material: str | None = None


class BuildingDecisionsOut(WireModel):
    """Quyết định đã lưu của người duyệt, đúng hình dạng thân `building` của N59 để FE gửi lại nguyên."""

    levels: list[LevelDecisionOut]
    roofs: list[RoofDecisionOut]
    picks: dict[str, BuildingSource]
    seen: list[str]


class ShiftMmOut(WireModel):
    """Độ dời mm của tầng trên: toạ độ tầng trên + độ dời = toạ độ tầng dưới (quy ước `packages.vision.stacking`)."""

    x: int
    y: int


class FloorStackOut(WireModel):
    """Kết quả chồng tầng trên lên tầng dưới `lowerRef` (NHA-11b, thiết kế §3 nhóm X) — chỉ phần FE cần.

    `trusted` = có độ dời và không vi phạm X-06: FE chỉ áp `shiftMm` làm căn ban đầu khi `trusted`, không thì người dùng
    tự căn. `shiftMm` vắng khi máy không trả lời. `hits`/`unchecked`: mã luật nhóm X vi phạm / chưa kiểm được.
    """

    lower_ref: str
    shift_mm: ShiftMmOut | None = None
    confidence: float
    trusted: bool
    hits: list[str]
    unchecked: list[str]


class FloorAssemblyOut(WireModel):
    """Kết quả ráp mái máy dựng của một tầng (NHA-34, NO-595): mã kết quả (`ROOF_STALE`, `ROOF_SHAPE_COMPLEX`,
    `NO_WALLS`…) và mã luật kiểm lúc ráp (M-04; với mái tầng thấp là gợi ý M-14). FE viết câu theo mã."""

    code: AssemblyCode
    hits: list[str]


class LowerRoofOut(FloorAssemblyOut):
    """Kết quả ráp mái tầng thấp của một tầng dưới (NHA-12): `upperRef` là tầng trên che nó."""

    upper_ref: str


class SetBuildingOut(WireModel):
    """`GET …/drawing-sets/{setId}/building`: công tắc, đề xuất, quyết định đã lưu, kết quả chồng tầng và ráp mái.

    `proposal` vắng khi công tắc tắt (`enabled: false`, mẫu N52) hoặc bộ chưa qua phân tích. `decisions` vắng khi
    chưa ai gửi quyết định (N60 khi đó xác nhận như trước NHA-06b). `stacking` (khoá là `levelRef` tầng trên) vắng khi
    bộ chưa được chồng tầng — chỉ bộ `confirmed` mới có, sau lượt quét `drawing_set.assemble` (NHA-11a). `assembly`
    (khoá là `levelRef` tầng mang mái) và `lowerRoofs` (khoá là `levelRef` tầng dưới) cũng chỉ bộ `confirmed` có, sau
    lượt ráp; vắng khi chưa có mục nào đọc được (NHA-34).
    """

    enabled: bool
    proposal: BuildingProposalOut | None = None
    decisions: BuildingDecisionsOut | None = None
    stacking: dict[str, FloorStackOut] | None = None
    assembly: dict[str, FloorAssemblyOut] | None = None
    lower_roofs: dict[str, LowerRoofOut] | None = None


BUILDING_DISABLED: Final = SetBuildingOut(enabled=False)
"""Phản hồi khi `DRAWING_SET_ENABLED` tắt."""


def _stack_out(stack: FloorStack, fresh: bool) -> dict[str, Any]:
    """Một kết quả chồng tầng ra dây: bỏ `revisions`, `basis`, `conflict`, `supportBasis`, `error`; vi phạm còn mã.

    `trusted` = độ dời tin được (`FloorStack.trusted`) **và** còn khớp tầng hiện tại (`fresh`); `shiftMm` vẫn ra khi
    có, FE chỉ xét `trusted`.
    """
    shift = None if stack.shift_mm is None else dict(zip(("x", "y"), stack.shift_mm, strict=True))
    return {
        "lower_ref": stack.lower_ref,
        "shift_mm": shift,
        "confidence": stack.confidence,
        "trusted": stack.trusted and fresh,
        "hits": [hit.code for hit in stack.hits],
        "unchecked": list(stack.unchecked),
    }


def _assembly_out(entry: FloorAssembly) -> dict[str, Any]:
    """Một kết quả ráp ra dây: mã kết quả, mã luật, và tầng trên với mái tầng thấp."""
    out: dict[str, Any] = {"code": entry.code, "hits": [hit.code for hit in entry.hits]}
    if isinstance(entry, LowerRoof):
        out["upper_ref"] = entry.upper_ref
    return out


def set_building_out(
    proposal: BuildingProposal | None,
    decisions: Decisions | None = None,
    stacking: Mapping[str, tuple[FloorStack, bool]] | None = None,
    assembly: Mapping[str, FloorAssembly] | None = None,
    lower_roofs: Mapping[str, LowerRoof] | None = None,
) -> SetBuildingOut:
    """Đề xuất, quyết định, kết quả chồng tầng và ráp mái của miền ra dây (`enabled=True`); `None` → khoá vắng.

    Mỗi mục `stacking` là (kết quả, còn khớp tầng hiện tại) — xem `building_read.read_stacking`.
    """
    if proposal is None:
        return SetBuildingOut(enabled=True)
    floors = house_proposal_out(HouseProposal(proposal.floors), ()).floors
    return SetBuildingOut.model_validate(
        {
            "enabled": True,
            "proposal": {
                **proposal.model_dump(exclude={"floors", "violations"}),
                "floors": floors,
                "violations": [hit.model_dump() | {"key": hit_key(hit)} for hit in proposal.violations],
            },
            "decisions": None if decisions is None else decisions.model_dump(),
            "stacking": None if stacking is None else {ref: _stack_out(*item) for ref, item in stacking.items()},
            "assembly": None if assembly is None else {ref: _assembly_out(item) for ref, item in assembly.items()},
            "lower_roofs": None
            if lower_roofs is None
            else {ref: _assembly_out(item) for ref, item in lower_roofs.items()},
        }
    )
