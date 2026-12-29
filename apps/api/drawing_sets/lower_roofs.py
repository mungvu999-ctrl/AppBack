"""Mái tầng thấp (sảnh/hiên/gara) của lịch `drawing_set.assemble` (NHA-12, thiết kế §2.C Câu 3, §3 X-06 và M-14).

Chạy sau bước chồng tầng (`stacking.stack_sets`), cùng hàm lịch. Mái tầng thấp của tầng *n* = phần đường bao tầng *n*
không bị tầng *n+1* phủ sau khi dời theo `building.stacking[<tầng n+1>]`. Tờ mái đọc được khối ở tầng này (MAI-01) thì
mái là các khối ấy, đúng dạng, dốc và cao độ; không thì là mái bằng AI chưa duyệt (dạng chưa đo: mặc định, cần duyệt).
Mỗi lượt:

1. **Chọn việc** (`_plan`), trên bộ `confirmed` có bản đóng băng đọc được:
   - *cặp trong phạm vi* (`_in_scope`): tầng dưới không mang `RoofSpec` (tầng trên cùng, tầng dưới tum có mái chính),
     tầng trên không phải tum/áp mái, tầng dưới không phải sân thượng. Tới lượt khi lượt chạy tầng dưới đã xong, mục
     chồng tầng tính trên đúng `revision` hiện tại của hai tài liệu, và khoá (tầng trên, `revisions`, độ dời, lượt
     chạy, chiều cao) khác khoá đã lưu ở `building.lowerRoofs[<tầng dưới>]`;
   - *mục cũ*: tầng có mục `lowerRoofs` mà không còn cặp nào trong phạm vi (mục chồng tầng mất, tầng trên bị loại/xoá,
     tầng dưới nay mang `RoofSpec`, tầng trên thành tum) → dọn: gỡ mái AI chưa sửa của mình, xoá mục.
2. **Ráp** (`_settle`) đúng đường của mái chính: khoá bộ → tầng → tài liệu, đọc lại dưới khoá, `settle` (M-11/M-16),
   `write_roofs`, lưu kết quả trong cùng giao dịch. Mái mang `source="ai"`, `reviewed=False` nên `readiness` báo
   `roofUnreviewed` tới khi người duyệt (M-10).

Cặp mang X-06 không bao giờ cho mái (`SHIFT_UNTRUSTED`): mái AI chưa sửa của lượt trước bị gỡ, kèm gợi ý M-14 khi
khung bao tầng dưới rộng hơn tầng trên > 1,5 m. Tầng đã có mái khác của máy (mái chính, id khác) → `MAIN_ROOF_PRESENT`,
không chồng thêm. Tầng mà phép ráp hỏng được lưu một mục đánh dấu hỏng (`code` `FAILED`, `error`) mang khoá hiện tại:
chỉ thử lại khi khoá đổi, nên tầng hỏng không chiếm chỗ của tầng lành. Ghi mái làm tăng `revision` tầng dưới, nên bước
chồng tầng tính lại cặp một lần và tầng tới lượt thêm một lần (mái như cũ, không ghi).

shortcut: mỗi tầng một mái tầng thấp, mái bằng (chữ L thành nhiều tấm từ NHA-10g); phần hở nhiều khối hay có lỗ →
gợi ý vẽ tay (NO-660). Mỗi chu kỳ đọc và kiểm bản đóng băng của mọi bộ đã xác nhận có mục chồng tầng tới `SET_CAP`
(NO-653).
"""

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets.assembly import (
    FLOOR_ERRORS,
    FLOOR_MODES,
    SWEEP_BATCH,
    Due,
    deferrable,
    envelope_refusal,
    floor_run,
    forget_restored,
    frozen_proposal,
    latest_run,
    lock_floor,
    roof_from_outline,
    roofed_rooms,
    room_outlines,
    sweep,
    wall_thickness,
    write_roofs,
)
from apps.api.drawing_sets.sheet_roofs import blocks_roof, floor_blocks
from apps.api.drawing_sets.stacking import ROW_CAP, SET_CAP
from apps.api.drawings.runs import FINAL_RUN_STATUSES
from apps.api.spatial_read.documents import (
    EMPTY_LAYER,
    FloorDocument,
    ensure_document,
    load_document,
    load_documents,
)
from packages.core.clock import Clock
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.drawings import UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.projects import Project
from packages.db.models.spatial import FloorDocumentRow
from packages.domain.drawing_set.assembly import LowerRoof, Refusal, roof_id, settle
from packages.domain.drawing_set.building import BuildingProposal, Measured, RoofSpec
from packages.domain.drawing_set.rules import RULES, TUM_LABELS, RuleHit, m14_lower_roof
from packages.domain.drawing_set.stacking import FloorStack
from packages.domain.spatial.model import Roof, SpatialLayer
from packages.domain.spatial.roof_blocks import RoofBlock
from packages.vision.roofs import XY, lower_excess_mm, lower_outline

_log: Final = logging.getLogger(__name__)

_CONFIDENCE: Final = 0.3  # dạng mái tầng thấp không đọc từ bản vẽ: cùng mức nguồn `default` của đề xuất mái
_MIN_DEPTH_MM: Final = RULES["M-14"].tolerance or 0
_KEY_FIELDS: Final = ("upperRef", "stackRevisions", "shiftMm", "runId", "heightMm")
_STALE: Final = ""  # `upperRef` của khoá dọn mục cũ: không trùng `levelRef` thật nào

type Key = tuple[object, ...]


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
    """Một tầng dưới tới lượt: bộ, tầng dưới, tầng trên che nó (`None` = dọn mục cũ), khoá lúc chọn."""

    set_id: str
    lower: _Floor
    upper: _Floor | None
    key: Key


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


def _in_scope(frozen: BuildingProposal, lower_ref: str, upper_ref: str) -> bool:
    """Cặp được nhận mái tầng thấp theo bản đóng băng (review PR 134, finding 1).

    Không khi tầng dưới đã mang `RoofSpec` (mái chính phủ trọn nó), khi tầng trên là tum/áp mái (phần hở quanh tum là
    sân thượng, không phải mái — `building._roofs` chỉ phủ tầng dưới tum khi mái tum bằng và người duyệt không bỏ), hay
    khi tầng dưới là sân thượng.
    """
    labels = {floor.floor_id: floor.storey_label for floor in frozen.floors}
    if any(spec.level_ref == lower_ref for spec in frozen.roofs):
        return False
    return labels.get(upper_ref) not in TUM_LABELS and labels.get(lower_ref) != "roof_terrace"


def lower_roof(
    below: SpatialLayer,
    above: SpatialLayer,
    stack: FloorStack,
    refs: tuple[str, str],
    *,
    own_id: str,
    level_id: str,
    height_mm: int,
    blocks: Sequence[RoofBlock] = (),
    refusal: Refusal | None = None,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]]:
    """Mái tầng thấp của tầng dưới (`refs`: tầng dưới, tầng trên) từ hai lớp tầng và mục chồng tầng, hay lý do không.

    Đường bao dưới = phòng có mái che (`roofed_rooms`); đường bao trên = **mọi** phòng (ban công tầng trên cũng là sàn
    che tầng dưới); mỗi bên nới nửa bề dày tường của chính nó. X-06 hay mục đánh dấu hỏng → `SHIFT_UNTRUSTED`. Tầng dưới
    đã có mái khác của máy → `MAIN_ROOF_PRESENT`. Không tường → `NO_WALLS`; không phần hở nào rộng quá 1,5 m →
    `NO_LOWER_ROOF`; phần hở nhiều khối, có lỗ, hay không dựng nổi bằng một mái → `ROOF_SHAPE_COMPLEX`. Gợi ý M-14 đi
    kèm mọi lần tầng dưới rộng hơn mà máy không dựng.

    `blocks`: khối mái đọc trên tờ mái cho tầng dưới (MAI-01): mái hiên, mái gara đúng dạng, dốc, cao độ ghi trên tờ.
    Khối đặt theo lưới trục nên không cần độ dời chồng tầng; độ dời tin được thì phần hở còn lại quanh khối là mái bằng.
    `refusal`: lý do phòng của một trong hai tầng không đáng tin (M-15): chỉ dựng được từ `blocks`.
    """
    lower_rooms, upper_rooms = roofed_rooms(below), room_outlines(above.rooms)
    sheet = _sheet_roof(below, upper_rooms, stack, blocks, (own_id, level_id, height_mm)) if blocks else None
    if sheet is not None:
        return sheet, ()
    if refusal is not None:
        return refusal, ()
    if stack.shift_mm is None or any(hit.code == "X-06" for hit in stack.hits):
        excess = lower_excess_mm(lower_rooms, upper_rooms)
        wider = excess is not None and excess > _MIN_DEPTH_MM
        return "SHIFT_UNTRUSTED", (m14_lower_roof(refs, "SHIFT_UNTRUSTED"),) if wider else ()
    if any(roof.id != own_id and roof.source == "ai" for roof in below.roofs):
        return "MAIN_ROOF_PRESENT", ()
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


def _sheet_roof(
    below: SpatialLayer,
    upper_rooms: Sequence[Sequence[XY]],
    stack: FloorStack,
    blocks: Sequence[RoofBlock],
    target: tuple[str, str, int],
) -> Roof | None:
    """Mái tầng thấp từ khối đọc trên tờ mái (`target` = id mái, id tầng, chiều cao tầng). `None` khi tầng đã có mái
    khác của máy, chưa có tường hay khối không dựng được: đường cũ quyết định."""
    own_id, level_id, height_mm = target
    thickness = wall_thickness(below)
    if thickness is None or any(roof.id != own_id and roof.source == "ai" for roof in below.roofs):
        return None
    dx, dy = stack.shift_mm or (0, 0)
    return blocks_roof(
        blocks,
        roofed_rooms(below) if stack.trusted else (),
        under=[[(x + dx, y + dy) for x, y in room] for room in upper_rooms],
        thickness_mm=thickness,
        own_id=own_id,
        level_id=level_id,
        height_mm=height_mm,
    )


def _mapping(value: object, event: str, set_id: str) -> Mapping[str, Any]:
    """`value` nếu là object JSON; rỗng (`None`) hay sai dạng → `{}`, sai dạng thì kèm cảnh báo."""
    if value is None or isinstance(value, Mapping):
        return value or {}
    _log.warning(event, extra={"set_id": set_id, "type": type(value).__name__})
    return {}


async def _sets(
    db: AsyncSession, set_cap: int
) -> list[tuple[str, Mapping[str, Any], Mapping[str, Any], BuildingProposal]]:
    """Bộ `confirmed` (dự án chưa xoá) có mục chồng tầng: id, `stacking`, `lowerRoofs`, bản đóng băng. Bộ không có bản
    đóng băng đọc được bị bỏ (`frozen_proposal` tự ghi cảnh báo khi bản lưu hỏng). Tối đa `set_cap` bộ theo id."""
    building = DrawingSetRow.building
    stmt = (
        select(DrawingSetRow.id, building["stacking"], building["lowerRoofs"], building["confirmed"])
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
    out: list[tuple[str, Mapping[str, Any], Mapping[str, Any], BuildingProposal]] = []
    for set_id, stacking, stored, confirmed in rows:
        frozen = frozen_proposal({"confirmed": confirmed}, set_id)
        if frozen is not None:
            stacks = _mapping(stacking, "drawing_set_lower_roof_stacking_unreadable", set_id)
            out.append((set_id, stacks, _mapping(stored, "drawing_set_lower_roof_stored_unreadable", set_id), frozen))
    return out


async def _floors(db: AsyncSession, set_ids: Sequence[str], row_cap: int) -> tuple[dict[str, _Floor], str | None]:
    """Hình mặt bằng có đích tầng (chưa loại, tầng chưa xoá) của các bộ → tầng của nó, kèm id bộ bị trần dòng cắt.

    Bộ bị cắt và mọi bộ sau nó thiếu hình: nơi gọi bỏ qua chúng ở lượt này, không thì một tầng trên vắng vì trần sẽ bị
    hiểu nhầm là "đã bị loại" và mái tầng thấp đang đúng bị dọn.
    """
    run = latest_run()
    stmt = (
        select(
            DrawingSetViewRow.set_id,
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
            # NO-885: tầng đã gỡ bản vẽ của hình này coi như hình đã loại: không nhận mái tầng thấp.
            UploadRow.removed_at.is_(None),
            FloorRow.deleted_at.is_(None),
        )
        .order_by(DrawingSetViewRow.set_id, DrawingSetViewRow.ord)
        .limit(row_cap)
    )
    rows = (await db.execute(stmt)).all()
    cut = None
    if len(rows) == row_cap:
        cut = rows[-1][0]
        _log.warning("drawing_set_lower_roof_rows_capped", extra={"cap": row_cap, "set_id": cut})
    floors = {
        view_id: _Floor(view_id, pk, revision, height, run_id, status in FINAL_RUN_STATUSES)
        for _, view_id, pk, revision, height, run_id, status in rows
    }
    return floors, cut


def _stored_key(stored: object) -> Key | None:
    """Khoá của kết quả mái tầng thấp đã lưu (dạng JSON), `None` khi chưa có."""
    if not isinstance(stored, Mapping):
        return None
    return tuple(stored.get(name) for name in _KEY_FIELDS)


def _pair_items(
    set_id: str,
    stacking: Mapping[str, Any],
    stored: Mapping[str, Any],
    frozen: BuildingProposal,
    floors: Mapping[str, _Floor],
) -> tuple[list[_Lower], set[str]]:
    """Cặp trong phạm vi tới lượt của một bộ, và mọi tầng dưới còn cặp trong phạm vi (dù chưa tới lượt).

    Mục chồng tầng sai dạng bị bỏ kèm cảnh báo (review PR 134, finding 3): một mục hỏng không chặn bộ khác.
    """
    items: list[_Lower] = []
    live: set[str] = set()
    for upper_ref, entry in stacking.items():
        if not isinstance(entry, Mapping):
            _log.warning("drawing_set_lower_roof_entry_unreadable", extra={"set_id": set_id, "upper": upper_ref})
            continue
        lower, upper = floors.get(str(entry.get("lowerRef"))), floors.get(upper_ref)
        if lower is None or upper is None or not _in_scope(frozen, lower.view_id, upper_ref):
            continue
        live.add(lower.view_id)
        revisions = entry.get("revisions")
        key = (upper_ref, revisions, entry.get("shiftMm"), lower.run_id, lower.height_mm)
        fresh = lower.ready and revisions == [lower.revision, upper.revision]
        if fresh and _stored_key(stored.get(lower.view_id)) != key:
            items.append(_Lower(set_id, lower, upper, key))
    return items, live


def _stale_items(set_id: str, stored: Mapping[str, Any], live: set[str], floors: Mapping[str, _Floor]) -> list[_Lower]:
    """Mục `lowerRoofs` không còn cặp trong phạm vi → việc dọn (review PR 134, finding 4).

    Bỏ qua mục mang cờ "người đã xoá" (giữ cờ dính), tầng dưới vắng hay đang chạy, và mục đánh dấu hỏng của chính phép
    dọn với cùng lượt chạy và chiều cao.
    """
    items: list[_Lower] = []
    for view_id, raw in stored.items():
        lower = floors.get(view_id)
        removed = isinstance(raw, Mapping) and raw.get("userRemoved") is True
        if view_id in live or lower is None or not lower.ready or removed:
            continue
        key = (_STALE, None, None, lower.run_id, lower.height_mm)
        if _stored_key(raw) != key:
            items.append(_Lower(set_id, lower, None, key))
    return items


async def _plan(db: AsyncSession, batch: int, set_cap: int, row_cap: int) -> list[_Lower]:
    """Việc của lượt này (bước 1 ở docstring module), tối đa `batch`: hai câu SQL, chọn bằng Python."""
    sets = await _sets(db, set_cap)
    floors, cut = await _floors(db, [set_id for set_id, *_ in sets], row_cap)
    due: list[_Lower] = []
    for set_id, stacking, stored, frozen in sets:
        if cut is not None and set_id >= cut:
            continue
        pairs, live = _pair_items(set_id, stacking, stored, frozen, floors)
        due += pairs + _stale_items(set_id, stored, live, floors)
    if len(due) > batch:
        _log.warning("drawing_set_lower_roof_batch_full", extra={"batch": batch, "dropped": len(due) - batch})
    return due[:batch]


def _previous(raw: object) -> LowerRoof | None:
    """Kết quả lượt trước của tầng. Mục đánh dấu hỏng không mang đủ lịch sử → `None`; mục thường hỏng dạng thì ném
    `ValidationError` (tầng thành `FAILED`, lần sau đã là mục đánh dấu hỏng)."""
    if raw is None:
        return None
    if isinstance(raw, Mapping) and "error" in raw:
        try:
            return LowerRoof.model_validate(raw)
        except ValidationError:
            return None
    return LowerRoof.model_validate(raw)


def _stack_of(building: Mapping[str, Any], set_id: str, lower_ref: str, upper_ref: str) -> FloorStack | None:
    """Mục chồng tầng của cặp đọc lại dưới khoá dòng bộ; `None` khi không còn việc: bộ mất bản đóng băng, mục vắng
    hay đổi tầng dưới, hoặc cặp ra khỏi phạm vi (`_in_scope`; lượt sau sẽ dọn)."""
    frozen = frozen_proposal(building, set_id)
    raw = (building.get("stacking") or {}).get(upper_ref)
    stack = None if raw is None else FloorStack.model_validate(raw)
    if frozen is None or stack is None or stack.lower_ref != lower_ref:
        return None
    return stack if _in_scope(frozen, lower_ref, upper_ref) else None


async def _pair_roof(
    db: AsyncSession,
    upper: _Floor,
    stack: FloorStack,
    summary: Mapping[str, object] | None,
    document: FloorDocument,
    floor: FloorRow,
    own_id: str,
    frozen: BuildingProposal | None,
) -> tuple[Roof | Refusal, tuple[RuleHit, ...]] | None:
    """Mái tầng thấp của cặp dưới khoá; `None` khi `revision` hai tài liệu khác `revisions` của mục chồng tầng (mục đã
    cũ, chờ bước chồng tầng tính lại). M-15 cho cả hai tầng: lượt chạy mang `OPEN_ENVELOPE`/`WALL_FRAGMENTS` thì phòng
    không tin được. `summary`: tóm tắt quality của lượt chạy tầng dưới; tầng trên chưa có tài liệu → lớp rỗng."""
    above = (await load_documents(db, [upper.floor_pk])).get(upper.floor_pk)
    if (document.revision, 0 if above is None else above.revision) != stack.revisions:
        return None
    upper_run = await floor_run(db, upper.floor_pk)
    refusal = envelope_refusal(summary) or envelope_refusal(None if upper_run is None else upper_run[2])
    blocks = [] if frozen is None else await floor_blocks(db, frozen, stack.lower_ref, document, floor.height_mm)
    refs = (stack.lower_ref, upper.view_id)
    layer = EMPTY_LAYER if above is None else above.layer
    return lower_roof(
        document.layer,
        layer,
        stack,
        refs,
        own_id=own_id,
        level_id=floor.level_id,
        height_mm=floor.height_mm,
        blocks=blocks,
        refusal=refusal,
    )


def _store(drawing_set: DrawingSetRow, view_id: str, entry: Mapping[str, Any] | None) -> None:
    """Ghi (hay xoá, khi `entry` là `None`) mục `lowerRoofs` của một tầng vào `building` đọc lại dưới khoá dòng bộ."""
    building: Mapping[str, Any] = drawing_set.building or {}
    kept = {ref: value for ref, value in (building.get("lowerRoofs") or {}).items() if ref != view_id}
    if entry is not None:
        kept[view_id] = entry
    drawing_set.building = {**building, "lowerRoofs": kept}


async def _clean_gone(db: AsyncSession, building: Mapping[str, Any], item: _Lower) -> bool:
    """Việc dọn không còn khi xét lại dưới khoá dòng bộ (NO-689): bộ mất bản đóng băng, hay `building.stacking` đọc lại
    nay có cặp trong phạm vi nhận tầng này làm tầng dưới (bước chồng tầng ghi xen sau lúc chọn).

    Cùng luật "còn cặp" của lúc chọn (`_pair_items` trên hình tầng hiện tại), nên mục của tầng trên đã bị loại hay đã
    ra khỏi phạm vi vẫn được dọn như cũ. Một câu SQL, chỉ trên đường dọn.
    """
    frozen = frozen_proposal(building, item.set_id)
    if frozen is None:
        return True
    stacking = _mapping(building.get("stacking"), "drawing_set_lower_roof_stacking_unreadable", item.set_id)
    floors, _ = await _floors(db, [item.set_id], ROW_CAP)
    _, live = _pair_items(item.set_id, stacking, {}, frozen, floors)
    return item.lower.view_id in live


async def _clean(
    db: AsyncSession, drawing_set: DrawingSetRow, item: _Lower, document: FloorDocument, own_id: str, clock: Clock
) -> str:
    """Dọn mục cũ qua `settle` với lý do `OUT_OF_SCOPE`: mái AI chưa sửa của mình bị gỡ, mái của người/đã sửa/đã duyệt
    giữ nguyên (M-11), rồi xoá mục — trừ khi người đã xoá mái (giữ mục để cờ dính không mất). `SKIPPED` khi việc dọn
    không còn dưới khoá (`_clean_gone`)."""
    if await _clean_gone(db, drawing_set.building or {}, item):
        return "SKIPPED"
    stored = _previous(((drawing_set.building or {}).get("lowerRoofs") or {}).get(item.lower.view_id))
    previous = await forget_restored(db, item.lower.floor_pk, own_id, stored)
    settled = settle(document.layer.roofs, own_id, "OUT_OF_SCOPE", previous)
    await write_roofs(db, item.lower.floor_pk, document, settled.roofs, clock)
    sticky = None
    if settled.user_removed and previous is not None:
        sticky = previous.model_copy(update={"code": "USER_REMOVED", "user_removed": True, "roof_ids": (), "hits": ()})
    _store(drawing_set, item.lower.view_id, None if sticky is None else sticky.model_dump(mode="json", by_alias=True))
    return settled.code


async def _settle(db: AsyncSession, item: _Lower, clock: Clock) -> str:
    """Ráp (hay dọn) mái tầng thấp của một tầng trong giao dịch của `db`; trả mã kết quả, `SKIPPED` khi việc không còn.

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
    upper = item.upper
    stack = None if upper is None else _stack_of(building, item.set_id, item.lower.view_id, upper.view_id)
    if upper is not None and stack is None:
        return "SKIPPED"
    created = await ensure_document(db, floor_pk=floor.pk, clock=clock)
    document = await load_document(db, floor.pk, for_update=True) or created  # cầu kiểu tĩnh như `_assemble_floor`
    own_id = roof_id(floor.pk, lower=True)
    if upper is None or stack is None:
        return await _clean(db, drawing_set, item, document, own_id, clock)
    outcome = await _pair_roof(
        db, upper, stack, run[2], document, floor, own_id, frozen_proposal(building, item.set_id)
    )
    if outcome is None:
        return "SKIPPED"
    built, hits = outcome
    previous = await forget_restored(
        db, floor.pk, own_id, _previous((building.get("lowerRoofs") or {}).get(item.lower.view_id))
    )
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
        hits=hits if settled.code == built else (),  # M-14 vô nghĩa khi người đã vẽ/sửa/xoá mái
        upper_ref=upper.view_id,
        stack_revisions=stack.revisions,
        shift_mm=stack.shift_mm,
    )
    _store(drawing_set, item.lower.view_id, entry.model_dump(mode="json", by_alias=True))
    return settled.code


async def _mark_failed(db: AsyncSession, item: _Lower, error: str) -> None:
    """Mục đánh dấu hỏng mang khoá lúc chọn (review PR 134, finding 2): tầng chỉ tới lượt lại khi khoá đổi.

    Giữ lịch sử của mục cũ khi đọc được (cờ "người đã xoá", id và dấu vân mái), nên lần ráp sau vẫn đúng M-11.
    """
    row = (
        await db.execute(
            select(DrawingSetRow)
            .where(DrawingSetRow.id == item.set_id, DrawingSetRow.status == "confirmed")
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return
    raw = ((row.building or {}).get("lowerRoofs") or {}).get(item.lower.view_id)
    try:
        previous = _previous(raw)
    except ValidationError:
        previous = None
    # NO-805: khoá mới thay `revision`, nên lần phục hồi trước lượt hỏng phải được tính vào lịch sử ngay bây giờ.
    previous = await forget_restored(db, item.lower.floor_pk, roof_id(item.lower.floor_pk, lower=True), previous)
    history = {} if previous is None else previous.model_dump(mode="json", by_alias=True)
    marker = {**history, "code": "FAILED", "error": error, "hits": [], **dict(zip(_KEY_FIELDS, item.key, strict=True))}
    _store(row, item.lower.view_id, marker)


async def _attempt(sessionmaker: async_sessionmaker[AsyncSession], item: _Lower, clock: Clock) -> str:
    """Ráp (hay dọn) một tầng trong giao dịch riêng; trả mã kết quả — cùng khuôn `assembly._attempt` (NO-720).

    Lỗi dữ liệu của tầng (`FLOOR_ERRORS`: lỗi có mã của `write_layer`, tài liệu hỏng, mục lưu hay mục chồng tầng sai
    dạng, shapely) → log, mục đánh dấu hỏng trong giao dịch mới, `FAILED`. Lỗi hạ tầng của DB (`deferrable`) →
    `DEFERRED`, không lưu gì. Lỗi lạ → mục đánh dấu hỏng rồi ném lại (R-16): lượt sau bỏ qua tầng tới khi khoá đổi.
    """
    extra = {"set_id": item.set_id, "floor_pk": item.lower.floor_pk}
    try:
        async with session_scope(sessionmaker) as db:
            return await _settle(db, item, clock)
    except FLOOR_ERRORS as exc:
        _log.exception("drawing_set_lower_roof_failed", extra=extra)
        error = type(exc).__name__
    except Exception as exc:
        if deferrable(exc):
            _log.warning("drawing_set_lower_roof_deferred", extra=extra | {"error": type(exc).__name__})
            return "DEFERRED"
        _log.exception("drawing_set_lower_roof_failed", extra=extra)
        async with session_scope(sessionmaker) as db:
            await _mark_failed(db, item, type(exc).__name__)
        raise
    async with session_scope(sessionmaker) as db:
        await _mark_failed(db, item, error)
    return "FAILED"


async def roof_lower_floors(
    sessionmaker: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    batch: int = SWEEP_BATCH,
    set_cap: int = SET_CAP,
    row_cap: int = ROW_CAP,
) -> Counter[str]:
    """Lõi của bước mái tầng thấp (tiêm được cho test): một lượt; trả số tầng theo mã kết quả.

    Mỗi tầng một giao dịch riêng (R-20: khoá và `write_layer` theo từng tầng); một tầng hỏng không chặn tầng khác
    (`_attempt`), lỗi lạ đầu tiên nổi lên sau khi cả lô đã chạy (`sweep`).
    """
    async with sessionmaker() as db:
        due = await _plan(db, batch, set_cap, row_cap)
    return await sweep(due, lambda item: _attempt(sessionmaker, item, clock))
