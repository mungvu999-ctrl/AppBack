"""Mái tầng thấp (sảnh/hiên/gara) của lịch `drawing_set.assemble` (NHA-12, thiết kế §2.C Câu 3, §3 X-06 và M-14).

Chạy sau bước chồng tầng (`stacking.stack_sets`), cùng hàm lịch. Mái tầng thấp của tầng *n* = phần đường bao tầng *n*
không bị tầng *n+1* phủ sau khi dời theo `building.stacking[<tầng n+1>]`; luôn là mái bằng AI chưa duyệt (dạng chưa
đo: mặc định, cần duyệt). Mỗi lượt:

1. **Chọn việc** (`_plan`): mục chồng tầng của bộ `confirmed` có bản đóng băng; tầng dưới không mang `RoofSpec` (tầng
   trên cùng, tầng dưới tum đã có mái chính) và lượt chạy mới nhất đã xong; mục chồng tầng tính trên đúng `revision`
   hiện tại của hai tài liệu (chưa thì chờ bước chồng tầng tính lại); khoá (tầng trên, `revisions`, độ dời, lượt chạy,
   chiều cao tầng) khác khoá đã lưu ở `building.lowerRoofs[<tầng dưới>]`.
2. **Ráp** (`_settle`) đúng đường của mái chính: khoá bộ → tầng → tài liệu, đọc lại dưới khoá, `settle` (M-11/M-16),
   `write_roofs`, lưu kết quả trong cùng giao dịch. Mái mang `source="ai"`, `reviewed=False` nên `readiness` báo
   `roofUnreviewed` tới khi người duyệt (M-10).

Cặp mang X-06 không bao giờ cho mái (`SHIFT_UNTRUSTED`): mái AI chưa sửa của lượt trước bị gỡ, kèm gợi ý M-14 khi
khung bao tầng dưới rộng hơn tầng trên > 1,5 m. Ghi mái làm tăng `revision` tầng dưới, nên bước chồng tầng tính lại cặp
một lần và tầng tới lượt thêm một lần (mái như cũ, không ghi).

shortcut: mỗi tầng một mái tầng thấp, mái bằng một chữ nhật; phần hở nhiều khối hay hình chữ L → gợi ý vẽ tay
(NO-660). Mỗi chu kỳ đọc mọi bộ đã xác nhận có mục chồng tầng tới `SET_CAP`, như bước chồng tầng (NO-653).
"""

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets.assembly import (
    FLOOR_MODES,
    SWEEP_BATCH,
    Due,
    envelope_refusal,
    floor_run,
    frozen_proposal,
    latest_run,
    lock_floor,
    roof_from_outline,
    roofed_rooms,
    room_outlines,
    wall_thickness,
    write_roofs,
)
from apps.api.drawing_sets.stacking import ROW_CAP, SET_CAP
from apps.api.drawings.runs import FINAL_RUN_STATUSES
from apps.api.spatial_read.codec import DocumentCorruptError
from apps.api.spatial_read.documents import (
    EMPTY_LAYER,
    FloorDocument,
    ensure_document,
    load_document,
    load_documents,
)
from packages.core.clock import Clock
from packages.core.errors import AppError
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.drawings import UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.projects import Project
from packages.db.models.spatial import FloorDocumentRow
from packages.domain.drawing_set.assembly import LowerRoof, Refusal, roof_id, settle
from packages.domain.drawing_set.building import Measured, RoofSpec
from packages.domain.drawing_set.rules import RULES, RuleHit, m14_lower_roof
from packages.domain.drawing_set.stacking import FloorStack
from packages.domain.spatial.model import Roof, SpatialLayer
from packages.vision.roofs import lower_excess_mm, lower_outline

_log: Final = logging.getLogger(__name__)

_CONFIDENCE: Final = 0.3  # dạng mái tầng thấp không đọc từ bản vẽ: cùng mức nguồn `default` của đề xuất mái
_MIN_DEPTH_MM: Final = RULES["M-14"].tolerance or 0


@dataclass(frozen=True, slots=True)
class _Floor:
    """Tầng của một hình: dòng tầng, `revision` tài liệu (0 khi chưa có), chiều cao, lượt chạy mới nhất."""

    view_id: str
    floor_pk: int
    revision: int
    height_mm: int
    run_id: str | None
    ready: bool


@dataclass(frozen=True, slots=True)
class _Lower:
    """Một tầng dưới tới lượt: bộ, tầng dưới và tầng trên che nó."""

    set_id: str
    lower: _Floor
    upper: _Floor


def _default(value: int | float | str) -> Measured:
    """Một giá trị mặc định của mái tầng thấp: không đọc từ bản vẽ, độ tin 0,3."""
    return Measured(value=value, confidence=_CONFIDENCE, source="default")


def flat_spec(level_ref: str) -> RoofSpec:
    """`RoofSpec` của mái tầng thấp: bằng, không độ đua, diềm ở đỉnh tường tầng dưới (cốt diềm rỗng); mọi trường là
    giá trị mặc định — dạng mái tầng thấp chưa đo, cần duyệt."""
    return RoofSpec(
        level_ref=level_ref,
        form=_default("flat"),
        pitch_deg=_default(0.0),
        quarter_turns=_default(0),
        eave_elevation_mm=None,
        overhang_mm=_default(0),
    )


def lower_roof(
    below: SpatialLayer,
    above: SpatialLayer,
    stack: FloorStack,
    refs: tuple[str, str],
    *,
    own_id: str,
    level_id: str,
    height_mm: int,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]]:
    """Mái tầng thấp của tầng dưới (`refs`: tầng dưới, tầng trên) từ hai lớp tầng và mục chồng tầng, hay lý do không.

    Đường bao dưới = phòng có mái che (`roofed_rooms`); đường bao trên = **mọi** phòng (ban công tầng trên cũng là sàn
    che tầng dưới); mỗi bên nới nửa bề dày tường của chính nó. X-06 hay mục đánh dấu hỏng → `SHIFT_UNTRUSTED`. Không
    tường → `NO_WALLS`; không phần hở nào rộng quá 1,5 m → `NO_LOWER_ROOF`; phần hở nhiều khối, có lỗ, hay không dựng
    nổi bằng một mái → `ROOF_SHAPE_COMPLEX`. Gợi ý M-14 đi kèm mọi lần tầng dưới rộng hơn mà máy không dựng.
    """
    lower_rooms, upper_rooms = roofed_rooms(below), room_outlines(above.rooms)
    if stack.shift_mm is None or any(hit.code == "X-06" for hit in stack.hits):
        excess = lower_excess_mm(lower_rooms, upper_rooms)
        wider = excess is not None and excess > _MIN_DEPTH_MM
        return "SHIFT_UNTRUSTED", (m14_lower_roof(refs, "SHIFT_UNTRUSTED"),) if wider else ()
    lower_t, upper_t = wall_thickness(below), wall_thickness(above)
    if lower_t is None or upper_t is None:
        return "NO_WALLS", ()
    outline = lower_outline(lower_rooms, lower_t / 2, upper_rooms, upper_t / 2, stack.shift_mm, _MIN_DEPTH_MM)
    if outline is None:
        return "NO_LOWER_ROOF", ()
    if outline == "no_rooms":
        return "NO_WALLS", ()
    if isinstance(outline, str):
        return "ROOF_SHAPE_COMPLEX", (m14_lower_roof(refs, outline),)
    spec = flat_spec(refs[0])
    roof, _ = roof_from_outline(outline, lower_t, spec, None, own_id=own_id, level_id=level_id, height_mm=height_mm)
    return roof, () if isinstance(roof, Roof) else (m14_lower_roof(refs, roof),)


async def _sets(db: AsyncSession, set_cap: int) -> list[tuple[str, Mapping[str, Any], Mapping[str, Any], set[str]]]:
    """Bộ `confirmed` (dự án chưa xoá) có mục chồng tầng và bản đóng băng: id, `stacking`, `lowerRoofs` đã lưu, các
    hình mang `RoofSpec` đóng băng. Tối đa `set_cap` bộ theo id, chạm trần thì ghi cảnh báo."""
    building = DrawingSetRow.building
    stmt = (
        select(
            DrawingSetRow.id, building["stacking"], building["lowerRoofs"], building[("confirmed", "proposal", "roofs")]
        )
        .join(Project, Project.id == DrawingSetRow.project_id)
        .where(
            DrawingSetRow.status == "confirmed",
            DrawingSetRow.deleted_at.is_(None),
            Project.deleted_at.is_(None),
            building["stacking"].is_not(None),
        )
        .order_by(DrawingSetRow.id)
        .limit(set_cap)
    )
    rows = (await db.execute(stmt)).all()
    if len(rows) == set_cap:
        _log.warning("drawing_set_lower_roof_sets_capped", extra={"cap": set_cap, "last_set_id": rows[-1][0]})
    return [
        (set_id, stacking or {}, stored or {}, {str(spec.get("levelRef")) for spec in roofs})
        for set_id, stacking, stored, roofs in rows
        if isinstance(roofs, list)
    ]


async def _floors(db: AsyncSession, set_ids: Sequence[str], row_cap: int) -> dict[str, _Floor]:
    """Hình mặt bằng có đích tầng (chưa loại, tầng chưa xoá) của các bộ → tầng của nó, tối đa `row_cap` dòng.

    Hình bị trần cắt chỉ vắng khỏi kết quả: cặp chạm nó không tới lượt ở lượt này, không bao giờ ghi sai.
    """
    run = latest_run()
    stmt = (
        select(
            DrawingSetViewRow.id,
            FloorRow.pk,
            func.coalesce(FloorDocumentRow.revision, 0),
            FloorRow.height_mm,
            run.c.id,
            run.c.status,
        )
        .join(UploadRow, UploadRow.id == DrawingSetViewRow.upload_id)
        .join(FloorRow, FloorRow.pk == UploadRow.floor_pk)
        .outerjoin(run, true())
        .outerjoin(FloorDocumentRow, FloorDocumentRow.floor_pk == FloorRow.pk)
        .where(
            DrawingSetViewRow.set_id.in_(set_ids),
            DrawingSetViewRow.excluded.is_(False),
            DrawingSetViewRow.target_mode.in_(FLOOR_MODES),
            FloorRow.deleted_at.is_(None),
        )
        .order_by(DrawingSetViewRow.set_id, DrawingSetViewRow.ord)
        .limit(row_cap)
    )
    rows = (await db.execute(stmt)).all()
    if len(rows) == row_cap:
        _log.warning("drawing_set_lower_roof_rows_capped", extra={"cap": row_cap})
    return {
        view_id: _Floor(view_id, pk, revision, height, run_id, status in FINAL_RUN_STATUSES)
        for view_id, pk, revision, height, run_id, status in rows
    }


def _stored_key(stored: object) -> tuple[object, ...] | None:
    """Khoá của kết quả mái tầng thấp đã lưu (dạng JSON), `None` khi chưa có."""
    if not isinstance(stored, Mapping):
        return None
    return tuple(stored.get(name) for name in ("upperRef", "stackRevisions", "shiftMm", "runId", "heightMm"))


async def _plan(db: AsyncSession, batch: int, set_cap: int, row_cap: int) -> list[_Lower]:
    """Các tầng dưới tới lượt (bước 1 ở docstring module), tối đa `batch`: hai câu SQL, chọn bằng Python."""
    sets = await _sets(db, set_cap)
    floors = await _floors(db, [set_id for set_id, *_ in sets], row_cap)
    due: list[_Lower] = []
    for set_id, stacking, stored, roofed in sets:
        for upper_ref, entry in stacking.items():
            lower, upper = floors.get(str(entry.get("lowerRef"))), floors.get(upper_ref)
            if lower is None or upper is None or not lower.ready or lower.view_id in roofed:
                continue
            revisions = entry.get("revisions")
            key = (upper_ref, revisions, entry.get("shiftMm"), lower.run_id, lower.height_mm)
            if revisions == [lower.revision, upper.revision] and _stored_key(stored.get(lower.view_id)) != key:
                due.append(_Lower(set_id, lower, upper))
    return due[:batch]


def _stack_of(building: Mapping[str, Any], item: _Lower) -> FloorStack | None:
    """Mục chồng tầng của cặp đọc lại dưới khoá dòng bộ; `None` khi không còn việc: bộ mất bản đóng băng, mục vắng
    hay đổi tầng dưới, hoặc tầng dưới nay mang `RoofSpec` (mái chính của nó do lượt ráp mái giữ)."""
    frozen = frozen_proposal(building, item.set_id)
    raw = (building.get("stacking") or {}).get(item.upper.view_id)
    stack = None if raw is None else FloorStack.model_validate(raw)
    if frozen is None or stack is None or stack.lower_ref != item.lower.view_id:
        return None
    return None if any(spec.level_ref == item.lower.view_id for spec in frozen.roofs) else stack


async def _built(
    db: AsyncSession,
    item: _Lower,
    stack: FloorStack,
    summary: Mapping[str, object] | None,
    below: SpatialLayer,
    above: FloorDocument | None,
    floor: FloorRow,
    own_id: str,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]]:
    """M-15 cho cả hai tầng (lượt chạy mang `OPEN_ENVELOPE`/`WALL_FRAGMENTS` thì phòng không tin được), rồi
    `lower_roof`. `summary`: tóm tắt quality của lượt chạy tầng dưới; tầng trên chưa có tài liệu → lớp rỗng."""
    upper_run = await floor_run(db, item.upper.floor_pk)
    refusal = envelope_refusal(summary) or envelope_refusal(None if upper_run is None else upper_run[2])
    if refusal is not None:
        return refusal, ()
    refs = (item.lower.view_id, item.upper.view_id)
    upper = EMPTY_LAYER if above is None else above.layer
    return lower_roof(below, upper, stack, refs, own_id=own_id, level_id=floor.level_id, height_mm=floor.height_mm)


async def _settle(db: AsyncSession, item: _Lower, clock: Clock) -> str:
    """Ráp mái tầng thấp của một tầng trong giao dịch của `db`; trả mã kết quả, hay `SKIPPED` khi việc không còn (J06).

    Như `assembly._assemble_floor`: mọi thứ đọc lại dưới khoá bộ → tầng → tài liệu tầng dưới, nên `settle` (M-11) xét
    đúng lớp sẽ ghi. Tài liệu tầng trên chỉ đọc; `revision` của hai tài liệu phải trùng `revisions` của mục chồng tầng,
    không thì mục đó đã cũ và tầng chờ bước chồng tầng tính lại.
    """
    locked = await lock_floor(db, Due(item.set_id, item.lower.view_id, item.lower.floor_pk))
    run = await floor_run(db, item.lower.floor_pk)
    if locked is None or run is None or run[1] not in FINAL_RUN_STATUSES:
        return "SKIPPED"
    drawing_set, floor = locked
    building: Mapping[str, Any] = drawing_set.building or {}
    stack = _stack_of(building, item)
    if stack is None:
        return "SKIPPED"
    created = await ensure_document(db, floor_pk=floor.pk, clock=clock)
    document = await load_document(db, floor.pk, for_update=True) or created  # cầu kiểu tĩnh như `_assemble_floor`
    above = (await load_documents(db, [item.upper.floor_pk])).get(item.upper.floor_pk)
    if (document.revision, 0 if above is None else above.revision) != stack.revisions:
        return "SKIPPED"
    own_id = roof_id(floor.pk, lower=True)
    built, hits = await _built(db, item, stack, run[2], document.layer, above, floor, own_id)
    stored: Mapping[str, Any] = building.get("lowerRoofs") or {}
    previous = LowerRoof.model_validate(stored[item.lower.view_id]) if item.lower.view_id in stored else None
    settled = settle(document.layer.roofs, own_id, built, previous)
    entry = LowerRoof(
        level_id=floor.level_id,
        run_id=run[0],
        revision=await write_roofs(db, floor.pk, document, settled.roofs, clock),
        height_mm=floor.height_mm,
        code=settled.code,
        fingerprint=settled.fingerprint,
        roof_ids=settled.roof_ids,
        user_removed=settled.user_removed,
        hits=hits if settled.code == built else (),
        upper_ref=item.upper.view_id,
        stack_revisions=stack.revisions,
        shift_mm=stack.shift_mm,
    )
    lower_roofs = {**stored, item.lower.view_id: entry.model_dump(mode="json", by_alias=True)}
    drawing_set.building = {**building, "lowerRoofs": lower_roofs}
    return settled.code


async def roof_lower_floors(
    sessionmaker: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    batch: int = SWEEP_BATCH,
    set_cap: int = SET_CAP,
    row_cap: int = ROW_CAP,
) -> Counter[str]:
    """Lõi của bước mái tầng thấp (tiêm được cho test): một lượt; trả số tầng theo mã kết quả.

    Mỗi tầng một giao dịch riêng (R-20: khoá và `write_layer` theo từng tầng). Một tầng hỏng (lỗi có mã của
    `write_layer`, tài liệu hỏng, mục lưu không đọc được) chỉ ghi log rồi đếm `FAILED`, được thử lại ở chu kỳ sau; lỗi
    hạ tầng (DB) không bị bắt (R-16).
    """
    async with sessionmaker() as db:
        due = await _plan(db, batch, set_cap, row_cap)
    done: Counter[str] = Counter()
    for item in due:
        try:
            async with session_scope(sessionmaker) as db:
                code = await _settle(db, item, clock)
        except (AppError, ValueError, DocumentCorruptError):
            _log.exception(
                "drawing_set_lower_roof_failed", extra={"set_id": item.set_id, "floor_pk": item.lower.floor_pk}
            )
            code = "FAILED"
        done[code] += 1
    return done
