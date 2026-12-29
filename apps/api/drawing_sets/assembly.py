"""Tác vụ ráp nhà `drawing_set.assemble` (NHA-07a, thiết kế §2.E): dựng mái AI cho tầng của bộ đã xác nhận.

Một lượt quét định kỳ (`jobs.assemble_drawing_sets`). Worker nhập module này, nên không nhập `fastapi` hay
`apps.api.core`. Mỗi lượt:

1. **Chọn việc** (`_due`, một câu SQL): hình có đích tầng của bộ `confirmed` chưa xoá mà bản đóng băng
   (`building.confirmed`, N60 ghi) có mái cho hình đó; lượt chạy mới nhất của tầng đã ở trạng thái cuối; không có bộ
   `confirmed` mới hơn nào cũng mang mái cho tầng đó; bộ ba dấu vân (id lượt chạy, `revision` tài liệu tầng, chiều cao
   tầng) khác bộ ba đã lưu ở `building.assembly`. Không đổi thì tầng không được đụng tới, kể cả đọc lớp.
2. **Ráp từng tầng** (`_assemble_floor`), mỗi tầng một giao dịch: khoá dòng bộ → tầng → tài liệu tầng (thứ tự của
   N60 và BE-00 §7), dựng mái từ đường bao phòng hiện tại, áp luật M-11/M-16 (`settle`) dưới khoá, ghi qua
   `write_layer(merge=…)` rồi lưu kết quả vào `building.assembly` trong cùng giao dịch.

Mái ghi ra mang `source="ai"`, `reviewed=False`: `readiness` báo `roofUnreviewed` cho tới khi người dùng duyệt (M-10).
Thông số mái lấy từ bản đóng băng, không tính lại đề xuất: mã mới triển khai sau lúc xác nhận không được cho mái khác
cái người dùng đã nhận. Bộ xác nhận mà chưa từng có quyết định (không có bản đóng băng) thì không có mái.

Tầng ráp hỏng được lưu một mục đánh dấu hỏng (`FAILED`) mang bộ ba lúc chọn (NO-599): chỉ thử lại khi bộ ba đổi, nên
tầng hỏng mãi không chiếm chỗ của lô mỗi chu kỳ.

shortcut: mỗi chu kỳ quét mọi bộ đã xác nhận bằng một truy vấn so bộ ba; khi số bộ lên hàng chục nghìn thì chuyển
sang chỉ quét bộ có tầng vừa đổi.
"""

import logging
import statistics
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any, Final, cast

from pydantic import JsonValue, ValidationError
from shapely.errors import GEOSException
from sqlalchemy import BigInteger, ColumnElement, Text, func, or_, select, true
from sqlalchemy import cast as sql_cast
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import LateralFromClause

from apps.api.drawing_sets.sheet_roofs import blocks_roof, floor_blocks
from apps.api.drawings.runs import FINAL_RUN_STATUSES
from apps.api.spatial_read.codec import DocumentCorruptError
from apps.api.spatial_read.documents import FloorDocument, ensure_document, load_document
from apps.api.spatial_write.writer import LayerWrite, write_layer
from packages.core.clock import Clock
from packages.core.errors import SYSTEM_PIPELINE, AppError
from packages.db.engine import session_scope
from packages.db.errors import translate_db_error
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.drawings import PipelineRunRow, UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.pipeline_orchestrate import PipelineRunModelsRow
from packages.db.models.projects import Project
from packages.db.models.spatial import FloorDocumentRow
from packages.db.models.versions import VersionRecord
from packages.domain.drawing_set.assembly import (
    FloorAssembly,
    Refusal,
    eave_above_floor_mm,
    open_air_room,
    roof_id,
    settle,
)
from packages.domain.drawing_set.building import BuildingProposal, LevelSpec, RoofSpec, machine_roof
from packages.domain.drawing_set.rules import RuleHit, m04_ridge
from packages.domain.spatial.model import Roof, Room, SpatialLayer
from packages.domain.spatial.roof_blocks import RoofBlock
from packages.domain.spatial.roof_build import RoofForm, mansard_steep, ridge_height_mm, roof_nodes
from packages.vision.roofs import (
    XY,
    WallLine,
    inside_frame,
    mansard_band_mm,
    roof_outline,
    roof_rects,
    walled_outline,
)

_log: Final = logging.getLogger(__name__)

ASSEMBLE_TASK: Final = "default.drawing_set.assemble"
ASSEMBLE_EVERY: Final = timedelta(seconds=60)
"""Chu kỳ quét = độ trễ tối đa từ lúc pipeline xong tới lúc có mái; 60 giây là sàn của `periodic` (`MIN_PERIOD_S`)."""
SWEEP_BATCH: Final = 200
"""Số tầng tối đa mỗi lượt quét; phần còn lại sang lượt sau (R-21)."""
FROZEN_VERSION: Final = 1
"""`schemaVersion` của bản đề xuất đóng băng trong `building.confirmed` (N60 ghi; route đọc và tác vụ này kiểm)."""

_ACTOR_NAME: Final = "hệ thống AI"  # tên hiển thị của pipeline (`apps.worker`; `apps.api` không được nhập worker)
FLOOR_MODES: Final = ("floor", "newFloor")
_UNROOFED: Final = frozenset({"loggia"})  # phòng không có mái che; sân thượng/ban công nhận theo tên (`open_air_room`)
_FORMS: Final = frozenset({"flat", "shed", "gable", "hip", "mansard"})
_SINGLE_FACE: Final = frozenset({"shed"})  # `roof_nodes` chỉ dựng dạng này trên một chữ nhật
_BAD_ENVELOPE: Final = frozenset({"OPEN_ENVELOPE", "WALL_FRAGMENTS"})  # M-15: phòng của lượt này không tin được
_RETIRED: Final[Refusal] = "OUT_OF_SCOPE"  # mã của tầng mà một bộ mới hơn nhắm tới mà không mang mái (NO-602)
FLOOR_ERRORS: Final = (AppError, ValueError, DocumentCorruptError, GEOSException)
"""Lỗi của dữ liệu một tầng (mái chính và mái tầng thấp): mục đánh dấu hỏng rồi đi tiếp; lỗi lạ cũng để mục nhưng
nổi lên ở cuối lượt (`_attempt`, `sweep`, R-16)."""


@dataclass(frozen=True, slots=True)
class Due:
    """Một tầng cần ráp: bộ, hình mặt bằng đại diện (`levelRef`) và tầng đích của nó."""

    set_id: str
    view_id: str
    floor_pk: int


@dataclass(frozen=True, slots=True)
class _Planned(Due):
    """Một tầng trong lô của `_due`, kèm id tầng và bộ ba dấu vân lúc chọn — khoá của mục đánh dấu hỏng."""

    level_id: str
    run_id: str
    revision: int
    height_mm: int


@dataclass(frozen=True, slots=True)
class _Merged:
    """Kết quả của hàm `merge` đưa cho `write_layer` (`MergeOutcome`): lớp mới, không đổi id nào."""

    layer: SpatialLayer
    id_map: Mapping[str, str]


def frozen_proposal(building: Mapping[str, Any] | None, set_id: str) -> BuildingProposal | None:
    """Bản đề xuất đóng băng trong `building.confirmed`; `None` khi chưa từng đóng băng.

    Bản lưu khác `FROZEN_VERSION`, hoặc không còn khớp mô hình hiện tại, cũng trả `None` kèm một dòng log: người gọi
    coi như không có bản đóng băng, chứ không hỏng mãi mãi vì một bộ đã xác nhận.
    """
    stored = (building or {}).get("confirmed")
    if stored is None:
        return None
    try:
        if stored["schemaVersion"] != FROZEN_VERSION:
            raise ValueError(f"schemaVersion {stored['schemaVersion']}")
        return BuildingProposal.model_validate(stored["proposal"])
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        _log.warning("set_building_frozen_unreadable", extra={"set_id": set_id, "error": type(exc).__name__})
        return None


def _stored(key: str) -> Any:
    """Một trường (dạng chữ) của kết quả ráp đã lưu cho hình đang xét; SQL NULL khi chưa lưu."""
    return func.jsonb_extract_path_text(DrawingSetRow.building, "assembly", DrawingSetViewRow.id, key)


def _below_revision() -> Any:
    """`revision` (dạng chữ) của tài liệu tầng dưới mà kết quả ráp đã lưu ghi (`belowFloorPk`); tài liệu mất → NULL."""
    below = aliased(FloorDocumentRow)
    owner = sql_cast(_stored("belowFloorPk"), BigInteger)
    return select(sql_cast(below.revision, Text)).where(below.floor_pk == owner).scalar_subquery()


def _frozen_roof(view_id: Any) -> Any:
    """JSONB tối thiểu mà `building` của một bộ phải chứa để bản đóng băng có mái cho hình `view_id`.

    Kèm `schemaVersion`: bản đóng băng `frozen_proposal` không đọc được thì không khớp, thay vì bị khoá mỗi phút.
    """
    roofs = func.jsonb_build_array(func.jsonb_build_object("levelRef", view_id))
    frozen = func.jsonb_build_object(
        "schemaVersion", FROZEN_VERSION, "proposal", func.jsonb_build_object("roofs", roofs)
    )
    return func.jsonb_build_object("confirmed", frozen)


def _newer_set_on_floor(floor_pk: Any, set_id: Any, *, roofed: bool) -> ColumnElement[bool]:
    """Có bộ `confirmed` tạo sau bộ `set_id` cùng nhắm tầng `floor_pk`, mà bản đóng băng **mang mái** cho hình của nó
    trên tầng đó (`roofed`) hay đọc được mà **không** mang (`not roofed`, NO-602). Tham số là cột (câu con tương quan
    với `_due`) hoặc giá trị (`_assemble_floor` xét lại dưới khoá).

    Chỉ bộ mới nhất được ráp một tầng: hai bộ mang `RoofSpec` khác nhau sẽ thay mái của nhau mãi, vì mỗi lượt ghi làm
    lệch `revision` trong bộ ba của bộ kia. Id bộ là ULID nên so id là so thời điểm tạo. Bộ mới hơn không mái không
    che bộ cũ (nó không bao giờ vào lô) mà buộc bộ cũ gỡ mái AI chưa sửa; bộ mới hơn không có bản đóng băng đọc được
    (FE cũ) không nói gì về mái nên không tính.
    """
    other_set, other_view, other_upload = aliased(DrawingSetRow), aliased(DrawingSetViewRow), aliased(UploadRow)
    has_roof = other_set.building.contains(_frozen_roof(other_view.id))
    frozen = func.jsonb_build_object("confirmed", func.jsonb_build_object("schemaVersion", FROZEN_VERSION))
    return (
        select(other_set.id)
        .join(other_view, other_view.set_id == other_set.id)
        .join(other_upload, other_upload.id == other_view.upload_id)
        .where(
            other_upload.floor_pk == floor_pk,
            other_set.id > set_id,
            other_set.status == "confirmed",
            other_set.deleted_at.is_(None),
            other_view.excluded.is_(False),
            other_view.target_mode.in_(FLOOR_MODES),
            other_upload.removed_at.is_(None),
            has_roof if roofed else other_set.building.contains(frozen) & ~has_roof,
        )
        .exists()
    )


def latest_run() -> LateralFromClause:
    """Câu con LATERAL: lượt chạy mới nhất chưa bị thay của tầng `FloorRow` đang xét (cột `id`, `status`).

    Dùng chung cho lô ráp mái (`_due`) và lô chồng tầng (`stacking`): cả hai coi tầng "xong" theo cùng một lượt chạy.
    """
    return (
        select(PipelineRunRow.id, PipelineRunRow.status)
        .where(PipelineRunRow.floor_pk == FloorRow.pk, PipelineRunRow.superseded_by.is_(None))
        .order_by(PipelineRunRow.created_at.desc(), PipelineRunRow.id.desc())
        .limit(1)
        .lateral("run")
    )


async def _due(db: AsyncSession, batch: int) -> list[_Planned]:
    """Các tầng tới lượt ráp, tối đa `batch` (xem bước 1 ở docstring module).

    Lượt chạy mới nhất tính theo **tầng** chứ không theo lượt tải của bộ: tầng được tải lại bản vẽ khác vẫn có mái
    bám theo tường mới. Điều kiện "bản đóng băng có mái cho hình này" là phép chứa JSONB, nên tầng không mang mái
    không bao giờ vào lô. Tầng mà một bộ mới hơn cũng mang mái thì thuộc về bộ đó (`_newer_set_on_floor`).
    """
    run = latest_run()
    revision = func.coalesce(FloorDocumentRow.revision, 0)
    stmt = (
        select(
            DrawingSetRow.id,
            DrawingSetViewRow.id,
            FloorRow.pk,
            FloorRow.level_id,
            run.c.id,
            revision,
            FloorRow.height_mm,
        )
        .select_from(DrawingSetRow)
        .join(Project, Project.id == DrawingSetRow.project_id)
        .join(DrawingSetViewRow, DrawingSetViewRow.set_id == DrawingSetRow.id)
        .join(UploadRow, UploadRow.id == DrawingSetViewRow.upload_id)
        .join(FloorRow, FloorRow.pk == UploadRow.floor_pk)
        .join(run, true())
        .outerjoin(FloorDocumentRow, FloorDocumentRow.floor_pk == FloorRow.pk)
        .where(
            DrawingSetRow.status == "confirmed",
            DrawingSetRow.deleted_at.is_(None),
            Project.deleted_at.is_(None),
            DrawingSetRow.building.contains(_frozen_roof(DrawingSetViewRow.id)),
            DrawingSetViewRow.excluded.is_(False),
            DrawingSetViewRow.target_mode.in_(FLOOR_MODES),
            # NO-885: tầng đã gỡ bản vẽ của hình này không còn nhận mái từ bộ (lớp của nó vừa bị xoá sạch).
            UploadRow.removed_at.is_(None),
            FloorRow.deleted_at.is_(None),
            run.c.status.in_(FINAL_RUN_STATUSES),
            ~_newer_set_on_floor(FloorRow.pk, DrawingSetRow.id, roofed=True),
            or_(
                _stored("runId").is_distinct_from(run.c.id),
                _stored("revision").is_distinct_from(sql_cast(revision, Text)),
                _stored("heightMm").is_distinct_from(sql_cast(FloorRow.height_mm, Text)),
                # NO-999: tầng dưới của mái Mansard đổi (chân mái đặt theo đường bao của nó)
                _stored("belowFloorPk").is_not(None) & _stored("belowRevision").is_distinct_from(_below_revision()),
                # NO-602: bộ mới hơn không mái xuất hiện (cần gỡ) hay biến mất (cần dựng lại) mà bộ ba không đổi
                (func.coalesce(_stored("code"), "") == _RETIRED)
                != _newer_set_on_floor(FloorRow.pk, DrawingSetRow.id, roofed=False),
            ),
        )
        .order_by(DrawingSetRow.id, DrawingSetViewRow.ord)
        .limit(batch)
    )
    return [_Planned(*row) for row in (await db.execute(stmt)).all()]


def critical_checks(summary: Mapping[str, object] | None) -> frozenset[str]:
    """Mã kiểm nghiêm trọng của lượt chạy; tóm tắt vắng hay sai hình dạng → rỗng."""
    checks = (summary or {}).get("criticalChecks")
    return frozenset(code for code in checks if isinstance(code, str)) if isinstance(checks, list) else frozenset()


def envelope_refusal(summary: Mapping[str, object] | None) -> Refusal | None:
    """M-15 cho mái tầng thấp: lượt chạy mang `OPEN_ENVELOPE`/`WALL_FRAGMENTS` → `ROOF_SHAPE_COMPLEX`.

    Mái chính thì tường hở chưa phải lý do từ chối: `build_roof(leaky=True)` tự xét đường bao có nằm trên tường không.

    Lượt chạy **hỏng** không tự nó là lý do từ chối: nó không ghi lớp, nên tầng chưa từng có lớp ra `NO_WALLS` ở
    `build_roof` (không tường), còn tầng đang mang lớp tốt của lượt trước thì giữ mái — một lượt chạy lại bị huỷ hay
    quá hạn không được làm mất mái đang khớp tường.
    """
    return None if _BAD_ENVELOPE.isdisjoint(critical_checks(summary)) else "ROOF_SHAPE_COMPLEX"


def _millimetres(metres: JsonValue) -> float:
    """Một số đo (m) trong node Pascal → mm."""
    return float(cast("float", metres)) * 1000


def _ridge_hits(spec: RoofSpec, form: RoofForm, nodes: tuple[dict[str, JsonValue], ...]) -> tuple[RuleHit, ...]:
    """M-04: cốt đỉnh người duyệt nhập so với cốt đỉnh tính từ độ dốc trên hình vừa dựng (mặt cao nhất).

    Chỉ kiểm khi có cả cốt đỉnh và cốt diềm là số, và mái có dốc. Vẫn dựng theo độ dốc; vi phạm chỉ ghi vào kết quả
    ráp, nên một cốt không đọc nổi thành số chỉ làm mất phép so chứ không làm mất mái.
    """
    ridge, eave = spec.ridge_elevation_mm, spec.eave_elevation_mm
    if ridge is None or eave is None or form == "flat":
        return ()
    try:
        ridge_mm, eave_mm = float(ridge.value), float(eave.value)
    except ValueError:
        return ()
    pitch = float(spec.pitch_deg.value)
    rise = max(
        ridge_height_mm(
            form,
            _millimetres(node["width"]),
            _millimetres(node["depth"]),
            pitch,
            steep_ratio=cast("float | None", node.get("mansardSteepWidthRatio")),
            steep_height=cast("float | None", node.get("mansardSteepHeightRatio")),
        )
        for node in nodes[1:]
    )
    hit = m04_ridge(spec.level_ref, round(ridge_mm), round(eave_mm + rise))
    return () if hit is None else (hit,)


def wall_thickness(layer: SpatialLayer) -> int | None:
    """Bề dày tường để nới đường bao mái: trung vị tường bao (không có thì mọi tường); không tường → `None`."""
    envelope = [wall.thickness_mm for wall in layer.walls if wall.kind == "envelope"]
    thicknesses = envelope or [wall.thickness_mm for wall in layer.walls]
    return statistics.median_low(thicknesses) if thicknesses else None


def room_outlines(rooms: Sequence[Room]) -> Sequence[Sequence[XY]]:
    """Đường bao (mm) của các phòng, dạng `packages.vision.roofs` nhận."""
    return [[(point.x, point.y) for point in room.outline] for room in rooms]


def roofed_rooms(layer: SpatialLayer, *, pitched: bool = False) -> Sequence[Sequence[XY]]:
    """Đường bao các phòng có mái che: bỏ loggia và phòng mang tên sân thượng/ban công (thiết kế §2.C Câu 5 bước 1).

    `pitched`: mái dốc phủ cả lô gia lõm vào thân nhà (nằm trong khung bao các phòng có mái khác, `inside_frame`):
    bỏ nó thì đường bao thành răng lược và mái vỡ thành nhiều mảnh (NO-994, mái Pháp can04 ra 5 mảnh). Mái bằng giữ
    luật cũ: lô gia lõm dưới mái bằng có thể lộ trời thật.
    """
    covered = [room for room in layer.rooms if not open_air_room(room.name)]
    outlines = room_outlines([room for room in covered if room.usage not in _UNROOFED])
    if not pitched:
        return outlines
    loggias = room_outlines([room for room in covered if room.usage in _UNROOFED])
    return [*outlines, *(loggia for loggia in loggias if inside_frame(loggia, outlines))]


def _wall_lines(layer: SpatialLayer) -> list[WallLine]:
    """Tim và bề dày (mm) của mọi tường, dạng `packages.vision.roofs` nhận."""
    lines = [(wall.centreline.start, wall.centreline.end, wall.thickness_mm) for wall in layer.walls]
    return [((start.x, start.y), (end.x, end.y), thickness) for start, end, thickness in lines]


def _sheet_roof(
    blocks: Sequence[RoofBlock],
    rooms: Sequence[Sequence[XY]],
    spec: RoofSpec,
    level: LevelSpec | None,
    thickness_mm: int,
    target: tuple[str, str, int],
) -> Roof | None:
    """Mái chính từ khối đọc trên tờ mái (`target` = id mái, id tầng, chiều cao tầng); cốt diềm người duyệt tự nhập dời
    cả mái. Không dựng được → `None`."""
    own_id, level_id, height_mm = target
    eave = eave_above_floor_mm(spec, level, height_mm)
    main = max(blocks, key=lambda b: (b.x1_mm - b.x0_mm) * (b.y1_mm - b.y0_mm))
    lift = 0.0 if eave == height_mm else eave - main.eave_mm
    lifted = [block.lifted(lift) for block in blocks]
    return blocks_roof(lifted, rooms, thickness_mm=thickness_mm, own_id=own_id, level_id=level_id, height_mm=height_mm)


def build_roof(
    layer: SpatialLayer,
    spec: RoofSpec,
    level: LevelSpec | None,
    *,
    own_id: str,
    level_id: str,
    height_mm: int,
    leaky: bool = False,
    below: SpatialLayer | None = None,
    blocks: Sequence[RoofBlock] = (),
    fragments: bool = False,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]]:
    """Mái AI của một tầng từ tường/phòng hiện tại và `RoofSpec` đã duyệt, hoặc lý do không dựng (M-01, M-12, M-15).

    Đường bao lấy từ các phòng có mái che, nới ra nửa bề dày tường bao (`wall_thickness`). Không tường hay không phòng →
    `NO_WALLS`. Phòng rời nhau hay có lỗ → `ROOF_SHAPE_COMPLEX`; phần còn lại ở `roof_from_outline`.
    `leaky`: lượt chạy báo tường bao hở, nên chỉ nhận đường bao nằm trên tường (`walled_outline`).
    `below`: lớp của tầng ngay dưới, chỉ dùng cho Mansard: chân mái đặt ở mép tầng dưới, đường bao mái nới ra đúng dải
    tầng dưới thò ra quanh tầng này (`_mansard_band`), để sườn dốc gãy đúng đỉnh tường áp mái lùi vào.
    `blocks`: khối mái đọc trên tờ mái cho tầng này (MAI-01, `floor_blocks`). Có thì mái là các khối ấy, không cần đường
    bao phòng; cốt diềm người duyệt tự nhập dời cả mái. Không dựng được mới quay về mái một dạng theo đường bao.
    `fragments`: lượt chạy báo tường vụn nên phòng sai (M-15): chỉ dựng được từ `blocks`, không dùng phòng.
    Phần tính hình chạy đồng bộ: vài đa giác, cỡ mili giây (dưới ngưỡng cần `to_thread` của R-23).
    """
    thickness = wall_thickness(layer)
    if thickness is None:
        return "NO_WALLS", ()
    if blocks:
        rooms = () if fragments else roofed_rooms(layer)
        sheet = _sheet_roof(blocks, rooms, spec, level, thickness, (own_id, level_id, height_mm))
        if sheet is not None:
            return sheet, ()
    if fragments:
        return "ROOF_SHAPE_COMPLEX", ()
    rooms = roofed_rooms(layer, pitched=spec.form.value != "flat")
    outline = walled_outline(rooms, thickness / 2, _wall_lines(layer)) if leaky else roof_outline(rooms, thickness / 2)
    if isinstance(outline, str):
        return ("NO_WALLS" if outline == "no_rooms" else "ROOF_SHAPE_COMPLEX"), ()
    band = _mansard_band(spec, outline, below)
    footprint = outline if band is None else roof_outline([outline], band)
    if isinstance(footprint, str):
        return "ROOF_SHAPE_COMPLEX", ()
    return roof_from_outline(
        footprint, thickness, spec, level, own_id=own_id, level_id=level_id, height_mm=height_mm, band_mm=band
    )


def _mansard_band(spec: RoofSpec, outline: Sequence[XY], below: SpatialLayer | None) -> float | None:
    """Quãng ngang sườn Mansard (mm): dải mà đường bao mái tầng dưới thò ra quanh `outline` (`mansard_band_mm`).

    Dạng khác Mansard, không có tầng dưới, tầng dưới không tường hay không dựng nổi đường bao → `None` (mái Mansard
    ngồi trên đỉnh tường, sườn theo tỉ lệ mặc định).
    """
    thickness = None if below is None or spec.form.value != "mansard" else wall_thickness(below)
    if below is None or thickness is None:
        return None
    lower = roof_outline(roofed_rooms(below, pitched=True), thickness / 2)
    return None if isinstance(lower, str) else mansard_band_mm(lower, outline)


def roof_from_outline(
    outline: Sequence[XY],
    thickness: int,
    spec: RoofSpec,
    level: LevelSpec | None,
    *,
    own_id: str,
    level_id: str,
    height_mm: int,
    band_mm: float | None = None,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]]:
    """Mái AI phủ một đường bao mái đã có (mái chính, hay mái tầng thấp của NHA-12), kèm vi phạm M-04.

    Mansard: `band_mm` là quãng ngang sườn dốc (`mansard_steep` tính quãng chung cho mọi mặt và hạ diềm theo nó), dốc
    phần trên là `spec.upper_pitch_deg`.

    Hình không phủ nổi bằng chữ nhật, mái một dốc trên nhiều chữ nhật, dạng lạ, hay thông số mà
    `roof_nodes`/`Roof` từ chối (kể cả trị số không đọc nổi thành số) → `ROOF_SHAPE_COMPLEX`.
    """
    rects = roof_rects(outline)
    form = str(spec.form.value)
    if isinstance(rects, str) or form not in _FORMS or (form in _SINGLE_FACE and len(rects.rects) > 1):
        return "ROOF_SHAPE_COMPLEX", ()
    try:
        pitch = float(spec.pitch_deg.value)
        eave: float = eave_above_floor_mm(spec, level, height_mm)
        run = top = None
        if form == "mansard":
            short = min(min(rect.along_mm, rect.across_mm) for rect in rects.rects)
            run, eave = mansard_steep(short, eave, pitch, band_mm)
            top = None if spec.upper_pitch_deg is None else float(spec.upper_pitch_deg.value)
        nodes = roof_nodes(
            rects,
            form=cast("RoofForm", form),
            pitch_deg=pitch,
            quarter_turns=int(spec.quarter_turns.value),
            eave_above_floor_mm=eave,
            overhang_mm=float(spec.overhang_mm.value),
            wall_thickness_mm=thickness,
            roof_id=own_id,
            mansard_run_mm=run,
            mansard_top_deg=top,
        )
        confidence = min(spec.form.confidence, spec.pitch_deg.confidence, spec.quarter_turns.confidence)
        roof = Roof(id=own_id, level_id=level_id, nodes=nodes, confidence=confidence, source="ai", reviewed=False)
    except ValueError as exc:
        _log.warning("drawing_set_roof_refused", extra={"level_id": level_id, "error": str(exc)[:200]})
        return "ROOF_SHAPE_COMPLEX", ()
    return roof, _ridge_hits(spec, cast("RoofForm", form), nodes)


async def floor_run(db: AsyncSession, floor_pk: int) -> tuple[str, str, Mapping[str, object] | None] | None:
    """`(id, trạng thái, tóm tắt quality)` của lượt chạy mới nhất chưa bị thay của tầng; chưa có lượt nào → `None`."""
    stmt = (
        select(PipelineRunRow.id, PipelineRunRow.status, PipelineRunModelsRow.quality_summary)
        .outerjoin(PipelineRunModelsRow, PipelineRunModelsRow.run_id == PipelineRunRow.id)
        .where(PipelineRunRow.floor_pk == floor_pk, PipelineRunRow.superseded_by.is_(None))
        .order_by(PipelineRunRow.created_at.desc(), PipelineRunRow.id.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).one_or_none()
    return None if row is None else (row[0], row[1], row[2])


async def _view_drawing_removed(db: AsyncSession, view_id: str) -> bool:
    """Tầng đã gỡ bản vẽ của hình `view_id` (`uploads.removed_at`, NO-885) — đọc **sau** khoá tầng.

    Câu riêng chứ không gộp vào câu khoá: lượt gỡ giữ `floors FOR UPDATE` tới lúc commit, và câu con của câu khoá vẫn
    đọc ảnh chụp cũ sau khi chờ khoá; câu mới (READ COMMITTED) mới thấy `removed_at` vừa ghi.
    """
    stmt = (
        select(UploadRow.removed_at.is_not(None))
        .join(DrawingSetViewRow, DrawingSetViewRow.upload_id == UploadRow.id)
        .where(DrawingSetViewRow.id == view_id)
    )
    return bool((await db.execute(stmt)).scalar_one_or_none())


async def lock_floor(db: AsyncSession, due: Due) -> tuple[DrawingSetRow, FloorRow] | None:
    """Dòng bộ (`FOR UPDATE`, cũng là khoá của `building`) rồi dòng tầng (`FOR SHARE`); `None` khi bộ không còn
    `confirmed`, đã xoá, tầng đã xoá, hoặc tầng đã gỡ bản vẽ của hình (NO-885: lớp vừa bị xoá sạch, không nhận mái)."""
    drawing_set = (
        await db.execute(
            select(DrawingSetRow)
            .where(
                DrawingSetRow.id == due.set_id,
                DrawingSetRow.status == "confirmed",
                DrawingSetRow.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    floor = (
        await db.execute(
            select(FloorRow)
            .where(FloorRow.pk == due.floor_pk, FloorRow.deleted_at.is_(None))
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if drawing_set is None or floor is None or await _view_drawing_removed(db, due.view_id):
        return None
    return drawing_set, floor


async def write_roofs(
    db: AsyncSession, floor_pk: int, document: FloorDocument, roofs: tuple[Roof, ...], clock: Clock
) -> int:
    """Ghi danh sách mái đã quyết lên lớp của tầng (đang giữ khoá tài liệu); trả `revision` sau lượt này.

    Danh sách không đổi thì không ghi, `revision` giữ nguyên (J06). `page_key` truyền đúng trang đang gắn tỉ lệ để
    `write_layer` không coi đây là lượt của bản vẽ khác (nó sẽ gỡ hết dấu duyệt của tầng).
    """
    if roofs == document.layer.roofs:
        return document.revision

    def merge(base: SpatialLayer, _scale: Decimal | None) -> _Merged:
        """Lớp đang có với danh sách mái đã quyết dưới khoá."""
        return _Merged(base.model_copy(update={"roofs": roofs}), {})

    written = await write_layer(
        db,
        floor_pk=floor_pk,
        base_revision=0,
        body=LayerWrite(None, None),
        actor_id=SYSTEM_PIPELINE,
        actor_name=_ACTOR_NAME,
        clock=clock,
        merge=merge,
        page_key=document.scale_page_key,
    )
    return written.revision


async def forget_restored[T: FloorAssembly](
    db: AsyncSession, floor_pk: int, own_id: str, previous: T | None
) -> T | None:
    """Lịch sử M-11 của tầng sau một lần phục hồi phiên bản (N19) kể từ lượt ráp trước (NO-601).

    Mái vắng chỉ là "người đã xoá" khi chính người xoá nó; phục hồi về ảnh chụp trước khi có mái cũng làm mái vắng.
    Có bản phục hồi mới hơn `previous.revision` → bỏ cờ "người đã xoá", và mái của máy chỉ tính là "từng có" khi bản
    "sau" của lần phục hồi mới nhất (chụp tài liệu thật) còn mang nó: người xoá mái sau khi phục hồi vẫn ra
    `USER_REMOVED`. Ảnh chụp đã bị gỡ (quá trần lưu giữ) tính như không có mái. Một câu SQL theo `(floor_pk, …)`.
    """
    if previous is None:
        return None
    roofs = VersionRecord.snapshot["document"]["layer"]["roofs"]
    latest = (
        select(roofs.contains([{"id": own_id}]))
        .where(
            VersionRecord.floor_pk == floor_pk,
            VersionRecord.restored_from_id.is_not(None),
            VersionRecord.floor_revision > previous.revision,
        )
        .order_by(VersionRecord.sequence.desc())
        .limit(1)
    )
    row = (await db.execute(latest)).first()
    if row is None:
        return previous
    return previous.model_copy(update={"user_removed": False, "roof_ids": (own_id,) if row[0] else ()})


async def _below(db: AsyncSession, frozen: BuildingProposal, view_id: str) -> tuple[int, FloorDocument] | None:
    """Tầng ngay dưới hình `view_id` (cốt thấp hơn gần nhất trong bản đóng băng) và tài liệu của nó, để đo dải Mansard.
    Chỉ đọc, không khoá: tài liệu này không bị ghi; nó đổi về sau thì `_due` thấy `revision` lệch và ráp lại (NO-999).
    Thiếu cốt, không có tầng dưới, đã gỡ bản vẽ hay chưa có tài liệu → `None`.
    """
    elevations = {
        level.level_ref: float(level.elevation_mm.value) for level in frozen.levels if level.elevation_mm is not None
    }
    own = elevations.get(view_id)
    lower = [ref for ref, mm in elevations.items() if own is not None and mm < own]
    if not lower:
        return None
    stmt = (
        select(UploadRow.floor_pk)
        .join(DrawingSetViewRow, DrawingSetViewRow.upload_id == UploadRow.id)
        .where(DrawingSetViewRow.id == max(lower, key=elevations.__getitem__), UploadRow.removed_at.is_(None))
    )
    floor_pk = await db.scalar(stmt)
    document = None if floor_pk is None else await load_document(db, floor_pk)
    return None if floor_pk is None or document is None else (floor_pk, document)


async def _assemble_floor(db: AsyncSession, due: Due, clock: Clock) -> str:
    """Ráp một tầng trong giao dịch của `db`; trả mã kết quả, hoặc `SKIPPED` khi việc không còn (J06).

    Mọi thứ đọc lại **dưới khoá**: bộ, tầng (`lock_floor`), lượt chạy mới nhất đã xong, tài liệu tầng (`FOR UPDATE`).
    Giữ khoá tài liệu từ đây nên lớp mà `settle` xét cũng là lớp `write_roofs` ghi lên: người dùng không ghi xen giữa
    được (M-11). Bộ mới hơn nhắm tầng này mà không mang mái → `OUT_OF_SCOPE`: gỡ mái AI chưa sửa (NO-602).
    """
    locked = await lock_floor(db, due)
    run = await floor_run(db, due.floor_pk)
    if locked is None or run is None or run[1] not in FINAL_RUN_STATUSES:
        return "SKIPPED"
    drawing_set, floor = locked
    building: Mapping[str, Any] = drawing_set.building or {}
    frozen = frozen_proposal(building, drawing_set.id)
    spec = next((roof for roof in frozen.roofs if roof.level_ref == due.view_id), None) if frozen else None
    if frozen is None or spec is None:
        return "SKIPPED"
    stored: Mapping[str, Any] = building.get("assembly") or {}
    previous = FloorAssembly.model_validate(stored[due.view_id]) if due.view_id in stored else None

    created = await ensure_document(db, floor_pk=floor.pk, clock=clock)
    # `or created` chỉ là cầu kiểu tĩnh: tầng đang bị khoá FOR SHARE nên dòng tài liệu không biến mất giữa hai câu.
    document = await load_document(db, floor.pk, for_update=True) or created
    own_id = roof_id(floor.pk)
    level = next((item for item in frozen.levels if item.level_ref == due.view_id), None)
    retired = await db.scalar(select(_newer_set_on_floor(floor.pk, drawing_set.id, roofed=False)))
    checks = critical_checks(run[2])
    below = await _below(db, frozen, due.view_id) if spec.form.value == "mansard" else None
    blocks = await floor_blocks(db, frozen, due.view_id, document, floor.height_mm) if machine_roof(spec) else []
    refusal: Refusal | None = _RETIRED if retired else None
    built, hits = (
        build_roof(
            document.layer,
            spec,
            level,
            own_id=own_id,
            level_id=floor.level_id,
            height_mm=floor.height_mm,
            leaky="OPEN_ENVELOPE" in checks,
            below=None if below is None else below[1].layer,
            blocks=blocks,
            fragments="WALL_FRAGMENTS" in checks,
        )
        if refusal is None
        else (refusal, ())
    )
    settled = settle(document.layer.roofs, own_id, built, await forget_restored(db, floor.pk, own_id, previous))
    # Tầng đã trao cho bộ mới hơn không mái luôn lưu `OUT_OF_SCOPE` (kể cả khi mái người đụng tới được giữ): `_due` so
    # chính mã này, nên mã khác sẽ làm tầng tới lượt lại mỗi chu kỳ. Lịch sử M-11 vẫn theo `settled`.
    code = _RETIRED if retired else settled.code
    entry = FloorAssembly(
        level_id=floor.level_id,
        run_id=run[0],
        revision=await write_roofs(db, floor.pk, document, settled.roofs, clock),
        height_mm=floor.height_mm,
        code=code,
        fingerprint=settled.fingerprint,
        roof_ids=settled.roof_ids,
        user_removed=settled.user_removed,
        hits=hits if code == "BUILT" else (),
        below_floor_pk=None if below is None else below[0],
        below_revision=None if below is None else below[1].revision,
    )
    assembly = {**stored, due.view_id: entry.model_dump(mode="json", by_alias=True)}
    drawing_set.building = {**building, "assembly": assembly}
    return code


def _triple(entry: FloorAssembly) -> tuple[str, int, int]:
    """Bộ ba dấu vân của một kết quả ráp đã lưu (id lượt chạy, `revision`, chiều cao) — đúng bộ `_due` so."""
    return entry.run_id, entry.revision, entry.height_mm


async def _mark_failed(sessionmaker: async_sessionmaker[AsyncSession], item: _Planned) -> None:
    """Mục đánh dấu hỏng (`FAILED`) mang bộ ba lúc chọn, trong giao dịch mới (NO-599): `_due` bỏ tầng tới khi bộ ba đổi.

    Giữ lịch sử của mục cũ khi đọc được (cờ "người đã xoá", id và dấu vân mái) nên lần ráp sau vẫn đúng M-11; mục cũ
    hỏng dạng thì như chưa từng ráp — `settle` xử hai trường hợp như nhau. Bộ đã rời `confirmed` hay bị xoá: bỏ qua.
    Mục đang lưu đã mang đúng bộ ba này với mã khác `FAILED` (lượt quét chồng vừa ráp xong tầng): giữ kết quả đó.
    """
    async with session_scope(sessionmaker) as db:
        row = (
            await db.execute(
                select(DrawingSetRow)
                .where(
                    DrawingSetRow.id == item.set_id,
                    DrawingSetRow.status == "confirmed",
                    DrawingSetRow.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            return
        building: Mapping[str, Any] = row.building or {}
        stored: Mapping[str, Any] = building.get("assembly") or {}
        try:
            previous = FloorAssembly.model_validate(stored[item.view_id]) if item.view_id in stored else None
        except ValidationError:
            previous = None
        triple = (item.run_id, item.revision, item.height_mm)
        if previous is not None and previous.code != "FAILED" and _triple(previous) == triple:
            return
        # NO-805: mục hỏng thay `revision`, nên lần phục hồi trước lượt hỏng phải được tính vào lịch sử ngay bây giờ.
        previous = await forget_restored(db, item.floor_pk, roof_id(item.floor_pk), previous)
        marker = FloorAssembly(
            level_id=item.level_id,
            run_id=item.run_id,
            revision=item.revision,
            height_mm=item.height_mm,
            code="FAILED",
            fingerprint=None if previous is None else previous.fingerprint,
            roof_ids=() if previous is None else previous.roof_ids,
            user_removed=previous is not None and previous.user_removed,
        )
        assembly = {**stored, item.view_id: marker.model_dump(mode="json", by_alias=True)}
        row.building = {**building, "assembly": assembly}


async def _attempt(sessionmaker: async_sessionmaker[AsyncSession], item: _Planned, clock: Clock) -> str:
    """Ráp một tầng trong giao dịch riêng; trả mã kết quả. Không tầng hỏng nào được thử lại mỗi chu kỳ (NO-599).

    Lỗi của dữ liệu một tầng (`FLOOR_ERRORS`: lỗi có mã của `write_layer`, tài liệu hỏng, kết quả lưu không đọc được,
    shapely) → log kèm vết, mục đánh dấu hỏng, `FAILED`, lượt đi tiếp. Lỗi hạ tầng của DB (`deferrable`: hết
    `lock_timeout` vì tầng đang bị khoá nơi khác, mất kết nối, hết pool) → log, `DEFERRED`, không lưu gì: chu kỳ sau
    thử lại. Lỗi lạ (`TypeError`, lỗi SQL của mã…) → mục đánh dấu hỏng rồi ném lại (R-16); `sweep` ráp nốt lô rồi mới
    để nó nổi lên, lượt sau bỏ qua tầng đó.
    """
    extra = {"set_id": item.set_id, "floor_pk": item.floor_pk}
    try:
        async with session_scope(sessionmaker) as db:
            return await _assemble_floor(db, item, clock)
    except FLOOR_ERRORS:
        _log.exception("drawing_set_assemble_floor_failed", extra=extra)
    except Exception as exc:
        if deferrable(exc):
            _log.warning("drawing_set_assemble_floor_deferred", extra=extra | {"error": type(exc).__name__})
            return "DEFERRED"
        _log.exception("drawing_set_assemble_floor_failed", extra=extra)
        await _mark_failed(sessionmaker, item)
        raise
    await _mark_failed(sessionmaker, item)
    return "FAILED"


def deferrable(exc: BaseException) -> bool:
    """Lỗi hạ tầng của DB (`translate_db_error` trả 503: hết `lock_timeout`, mất kết nối, hết pool): việc của tầng để
    chu kỳ sau, không lưu gì. Chỉ xét lỗi của SQLAlchemy — `OSError` ngoài DB (đĩa, mạng tới kho) là lỗi lạ."""
    return isinstance(exc, SQLAlchemyError) and translate_db_error(exc) is not None


async def sweep[ItemT](items: Sequence[ItemT], attempt: Callable[[ItemT], Awaitable[str]]) -> Counter[str]:
    """Chạy `attempt` cho từng việc của lô theo thứ tự; trả số việc theo mã kết quả (review PR 147, finding 1).

    `attempt` tự lo lỗi biết trước và để mục đánh dấu hỏng trước khi ném lỗi lạ, nên ở đây lỗi lạ chỉ được giữ lại
    (cái đầu tiên) và ném ra sau việc cuối: N tầng hỏng cùng một lỗi của mã tốn một chu kỳ chứ không phải N.
    """
    done: Counter[str] = Counter()
    failure: Exception | None = None
    for item in items:
        try:
            done[await attempt(item)] += 1
        except Exception as exc:  # noqa: BLE001 — `attempt` đã log kèm vết và để mục hỏng; ném lại ở cuối lô
            failure = failure or exc
    if failure is not None:
        raise failure
    return done


async def assemble_sets(
    sessionmaker: async_sessionmaker[AsyncSession], clock: Clock, *, batch: int = SWEEP_BATCH
) -> Counter[str]:
    """Lõi của `drawing_set.assemble` (tiêm được cho test): một lượt quét; trả số tầng theo mã kết quả.

    Mỗi tầng một giao dịch riêng (R-20: khoá và `write_layer` theo từng tầng, không gom được). Tầng hỏng không chặn
    tầng khác (`_attempt`): đếm `FAILED` kèm mục đánh dấu hỏng, hay `DEFERRED` khi DB tạm không phục vụ được; lỗi lạ
    đầu tiên nổi lên sau khi cả lô đã chạy (`sweep`).
    """
    async with sessionmaker() as db:
        due = await _due(db, batch)
    return await sweep(due, lambda item: _attempt(sessionmaker, item, clock))
