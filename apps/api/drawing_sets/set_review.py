"""N59 — lưu bản duyệt của bộ hồ sơ (GV, W20): thay **cả** danh sách hình, `revision` tăng một.

Luật thay thế (K-32a §3): hình máy (`ai`) không bao giờ mất — vắng khỏi danh sách thì giữ nguyên, có mặt thì chỉ
được sửa khung/loại/tầng/đích/`excluded`, không đổi tệp hay trang; hình người vẽ (`user`) vắng khỏi danh sách thì xoá.
Thứ tự hình = thứ tự trong danh sách, hình máy vắng đứng sau. `body.name` (K-65) có thì đặt lại tên bộ, vắng thì giữ.

Thắng thua quyết bằng **một** câu `UPDATE … WHERE revision = :base RETURNING` (K07, mẫu `project_settings`), khoá luôn
dòng bộ tới hết giao dịch: hai lượt lưu song song cùng base → đúng một bên thắng, bên kia 409 (C14). Câu đó trả 0 dòng
thì mới đọc hiện trạng để tách lượt gửi lặp của chính người ghi (C09b) khỏi xung đột thật.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.core.auth import Principal
from apps.api.drawing_sets.analysis import review_roof_lines
from apps.api.drawing_sets.errors import DRAWING_SET_CONFIRMED, DRAWING_SET_NOT_READY
from apps.api.drawing_sets.set_read import load_set, set_wire
from apps.api.drawing_sets.set_schemas import (
    BuildingDecisionsIn,
    DrawingSetOut,
    FloorTargetIn,
    NewFloorTargetIn,
    ViewEditIn,
    ViewsBodyIn,
)
from packages.core.clock import Clock
from packages.core.error_codes import VALIDATION
from packages.core.errors import VersionConflictError
from packages.core.ids import new_id
from packages.db.models.drawing_sets import DrawingSetFileRow, DrawingSetRow, DrawingSetViewRow
from packages.db.models.floors import FloorRow
from packages.domain.drawing_set.decisions import Decisions
from packages.storage.port import ObjectStorage

ORD_SHIFT: Final = 100_000
"""Dời `ord` của mọi hình trước khi đánh lại 0..n-1: tránh vấp UNIQUE `(set_id, ord)` giữa chừng."""
USER_CONFIDENCE: Final = 1.0
"""Độ tin của giá trị người duyệt gõ (loại, số tầng) — người là nguồn chắc nhất."""
ROOF_CROP_TOLERANCE: Final = 1e-4
"""Lệch khung (tỉ lệ trang) vẫn coi là cùng khung khi quyết đọc lại `roofLines` (NO-750). Client gửi lại khung qua số
thực JS (canvas float32, sai ~1e-7), so tuyệt đối thì lượt lưu nào cũng đọc lại PDF; 1e-4 trang (~0,08 mm trên khổ
A1, dưới một điểm ảnh của màn duyệt) nhỏ hơn mọi lần kéo khung thật."""


@dataclass(frozen=True, slots=True)
class _Context:
    """Những gì cần để kiểm một bản duyệt: tệp lành (số trang, khoá gốc của tệp PDF), hình hiện có, tầng chưa xoá."""

    pages: Mapping[str, int]
    pdf_keys: Mapping[str, str]
    views: Mapping[str, DrawingSetViewRow]
    floors: Mapping[str, int]


def body_digest(body: ViewsBodyIn) -> str:
    """SHA-256 của thân đã chuẩn hoá (JSON khoá sắp): cùng thân sau NFC luôn cùng băm (C09b, C16)."""
    raw = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _check_status(drawing_set: DrawingSetRow) -> None:
    """Chỉ bộ `review` nhận bản duyệt: đã xác nhận → 409 `DRAWING_SET_CONFIRMED`, khác → 409 `DRAWING_SET_NOT_READY`."""
    if drawing_set.status == "confirmed":
        raise DRAWING_SET_CONFIRMED.error()
    if drawing_set.status != "review":
        raise DRAWING_SET_NOT_READY.error()


async def _context(db: AsyncSession, drawing_set: DrawingSetRow) -> _Context:
    """Ba câu SQL cố định: tệp `complete` (số trang, loại, khoá gốc), hình của bộ, `level_id → pk` của tầng chưa xoá."""
    files = (
        await db.execute(
            select(
                DrawingSetFileRow.id,
                DrawingSetFileRow.page_count,
                DrawingSetFileRow.sniffed_kind,
                DrawingSetFileRow.original_key,
            ).where(DrawingSetFileRow.set_id == drawing_set.id, DrawingSetFileRow.status == "complete")
        )
    ).all()
    views = {
        row.id: row
        for row in (
            await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.set_id == drawing_set.id))
        ).scalars()
    }
    floors = dict(
        (
            await db.execute(
                select(FloorRow.level_id, FloorRow.pk).where(
                    FloorRow.project_id == drawing_set.project_id, FloorRow.deleted_at.is_(None)
                )
            )
        )
        .tuples()
        .all()
    )
    return _Context(
        pages={file.id: file.page_count or 0 for file in files},
        pdf_keys={file.id: file.original_key for file in files if file.sniffed_kind == "pdf" and file.original_key},
        views=views,
        floors=floors,
    )


def _check_edit(index: int, edit: ViewEditIn, context: _Context, seen: set[str]) -> None:
    """Một hình hợp lệ với bộ: id có thật, không lặp; hình máy giữ tệp/trang; tệp lành; trang có; tầng có thật."""
    field = f"body.views.{index}"
    if edit.id is not None:
        current = context.views.get(edit.id)
        if current is None or edit.id in seen:
            raise VALIDATION.error(field=f"{field}.id")
        seen.add(edit.id)
        if current.source == "ai" and current.file_id != edit.file_id:
            raise VALIDATION.error(field=f"{field}.fileId")
        if current.source == "ai" and current.page_index != edit.page_index:
            raise VALIDATION.error(field=f"{field}.pageIndex")
    if edit.file_id not in context.pages:
        raise VALIDATION.error(field=f"{field}.fileId")
    if edit.page_index >= context.pages[edit.file_id]:
        raise VALIDATION.error(field=f"{field}.pageIndex")
    if isinstance(edit.target, FloorTargetIn) and edit.target.floor_id not in context.floors:
        raise VALIDATION.error(field=f"{field}.target")


def _check_building(building: BuildingDecisionsIn, edits: Sequence[ViewEditIn]) -> None:
    """Mỗi quyết định trỏ tới một hình mặt bằng đang dùng trong **chính bản duyệt này**, mỗi hình một quyết định.

    Sai → 422 `field` `body.building.<levels|roofs>.<i>.levelRef`. Hình người vẽ thêm chưa có id nên chưa nhận
    quyết định ở lượt lưu đầu tiên của nó.
    """
    plans = {edit.id for edit in edits if edit.id is not None and edit.kind == "plan" and not edit.excluded}
    levels, roofs = [item.level_ref for item in building.levels], [item.level_ref for item in building.roofs]
    for group, refs in (("levels", levels), ("roofs", roofs)):
        seen: set[str] = set()
        for index, ref in enumerate(refs):
            if ref not in plans or ref in seen:
                raise VALIDATION.error(field=f"body.building.{group}.{index}.levelRef")
            seen.add(ref)


async def _new_roof_lines(
    storage: ObjectStorage, edits: Sequence[ViewEditIn], context: _Context
) -> dict[int, dict[str, Any] | None]:
    """`roofLines` mới theo chỉ số trong `edits`; giá trị `None` = bỏ `roofLines` cũ của hình đó.

    Đọc cho hình xếp `roof` mà chưa có (NO-675: người duyệt đổi loại sang mái, hình người vẽ mới) hay có nhưng đã cũ
    (NO-750, `_stale_roof_lines`). Hình cũ đọc hỏng, hay không còn là mái, thì bỏ nét cũ để lượt lưu sau đọc lại. Hình
    không đổi vùng không đọc lại, nên lượt lưu thường không chạm kho. Chạy **trước** câu giành `revision`: đọc tệp gốc +
    PDFium không giữ khoá dòng bộ. Lỗi kho → `None` từ `review_roof_lines` (hình mới thì vắng khỏi kết quả).
    """
    stored = [context.views.get(edit.id) if edit.id is not None else None for edit in edits]
    stale = {index for index, edit in enumerate(edits) if _stale_roof_lines(stored[index], edit)}
    wanted = sorted(
        (edit.file_id, edit.page_index, index)
        for index, edit in enumerate(edits)
        if edit.kind == "roof" and (index in stale or not _has_roof_lines(stored[index]))
    )
    crops = [(file_id, page, edits[index].crop) for file_id, page, index in wanted]
    views = [(file_id, page, (c.x_ratio, c.y_ratio, c.width_ratio, c.height_ratio)) for file_id, page, c in crops]
    docs = await review_roof_lines(storage, context.pdf_keys, views)
    out: dict[int, dict[str, Any] | None] = dict.fromkeys(stale)
    return out | {index: doc for (_, _, index), doc in zip(wanted, docs, strict=True) if doc is not None}


def _has_roof_lines(view: DrawingSetViewRow | None) -> bool:
    """Hình đã lưu có `machine.roofLines` (đọc rồi, bất kể kết quả); hình mới (`None`) thì chưa."""
    return view is not None and isinstance(view.machine, dict) and "roofLines" in view.machine


def _stale_roof_lines(view: DrawingSetViewRow | None, edit: ViewEditIn) -> bool:
    """NO-750: hình đã có `roofLines` mà tệp, trang hay khung (lệch quá `ROOF_CROP_TOLERANCE`) đổi → nét ứng với vùng cũ.

    `excluded` không tính: nét mái chỉ phụ thuộc vùng ảnh, bỏ ra rồi dùng lại hình không đổi vùng. Khung đã lưu thiếu
    khoá hay không phải số → coi là đổi (đọc lại an toàn hơn giữ nét sai).
    """
    if view is None or not _has_roof_lines(view):
        return False
    if (view.file_id, view.page_index) != (edit.file_id, edit.page_index):
        return True
    saved = view.crop if isinstance(view.crop, dict) else {}
    return any(
        not isinstance(saved.get(key), int | float) or abs(saved[key] - value) > ROOF_CROP_TOLERANCE
        for key, value in edit.crop.model_dump().items()
    )


def _target_columns(edit: ViewEditIn, floors: Mapping[str, int]) -> dict[str, Any]:
    """Cột đích của một hình theo `target` (vắng = xoá đích)."""
    target = edit.target
    columns: dict[str, Any] = {
        "target_mode": None if target is None else target.mode,
        "target_floor_pk": None,
        "new_floor_id": None,
        "new_floor_name": None,
        "replace_drawing": False,
    }
    if isinstance(target, FloorTargetIn):
        columns |= {"target_floor_pk": floors[target.floor_id], "replace_drawing": bool(target.replace)}
    elif isinstance(target, NewFloorTargetIn):
        columns |= {"new_floor_id": target.floor_id, "new_floor_name": target.name}
    elif target is not None:
        columns["new_floor_name"] = target.name
    return columns


def _apply_edit(view: DrawingSetViewRow, edit: ViewEditIn, ord_: int, floors: Mapping[str, int]) -> None:
    """Ghi một hình: khung, loại, số tầng, đích, `excluded`; loại/số tầng người đổi → độ tin 1, `machine` giữ nguyên."""
    if edit.kind != view.kind:
        view.kind, view.kind_confidence = edit.kind, USER_CONFIDENCE
    if edit.storey_no != view.storey_no:
        view.storey_no, view.storey_confidence = edit.storey_no, None if edit.storey_no is None else USER_CONFIDENCE
    view.ord, view.file_id, view.page_index = ord_, edit.file_id, edit.page_index
    view.crop, view.excluded = edit.crop.model_dump(), edit.excluded
    for column, value in _target_columns(edit, floors).items():
        setattr(view, column, value)


async def _rewrite_views(
    db: AsyncSession,
    drawing_set: DrawingSetRow,
    edits: Sequence[ViewEditIn],
    context: _Context,
    clock: Clock,
    roof_lines: Mapping[int, dict[str, Any] | None],
) -> None:
    """Thay danh sách hình theo luật ở docstring module (đã kiểm hợp lệ trước đó); `roof_lines` (chỉ số → nét mái mới
    đọc, `None` = bỏ nét cũ) thay `machine.roofLines` của hình đó, phần còn lại của `machine` giữ nguyên."""
    listed = {edit.id for edit in edits if edit.id is not None}
    dropped = [view_id for view_id, view in context.views.items() if view.source == "user" and view_id not in listed]
    if dropped:
        await db.execute(delete(DrawingSetViewRow).where(DrawingSetViewRow.id.in_(dropped)))
    await db.execute(
        update(DrawingSetViewRow)
        .where(DrawingSetViewRow.set_id == drawing_set.id, DrawingSetViewRow.id.not_in(dropped))
        .values(ord=DrawingSetViewRow.ord + ORD_SHIFT)
    )
    await db.flush()
    for ord_, edit in enumerate(edits):
        view = context.views.get(edit.id) if edit.id is not None else None
        if view is None:
            view = DrawingSetViewRow(
                id=new_id("dwv", clock), set_id=drawing_set.id, source="user", kind=edit.kind, kind_confidence=1.0
            )
            db.add(view)
        _apply_edit(view, edit, ord_, context.floors)
        if ord_ in roof_lines:
            kept_machine = {key: value for key, value in (view.machine or {}).items() if key != "roofLines"}
            doc = roof_lines[ord_]
            view.machine = kept_machine if doc is None else kept_machine | {"roofLines": doc}
    kept = sorted(
        (view for view in context.views.values() if view.source == "ai" and view.id not in listed), key=lambda v: v.ord
    )
    for offset, view in enumerate(kept, start=len(edits)):
        view.ord = offset
    await db.flush()


async def _claim_revision(
    db: AsyncSession, set_id: str, base_version: int, writer: str, digest: str
) -> DrawingSetRow | None:
    """Câu quyết thắng thua (K07): tăng `revision` khi base còn khớp và bộ còn `review`; `None` khi không."""
    stmt = (
        update(DrawingSetRow)
        .where(
            DrawingSetRow.id == set_id,
            DrawingSetRow.revision == base_version,
            DrawingSetRow.status == "review",
            DrawingSetRow.deleted_at.is_(None),
        )
        .values(revision=DrawingSetRow.revision + 1, last_writer_id=writer, last_body_sha256=digest)
        .returning(DrawingSetRow)
    )
    return (await db.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()


async def replace_views(
    db: AsyncSession,
    storage: ObjectStorage,
    *,
    project_id: str,
    set_id: str,
    base_version: int,
    body: ViewsBodyIn,
    principal: Principal,
    clock: Clock,
) -> DrawingSetOut:
    """N59 — lưu bản duyệt nếu `base_version` còn khớp; lượt lặp của chính người ghi → 200 không đổi gì (C09b).

    Quyết định của người duyệt (`body.building`, NHA-06b) lưu vào `building.decisions` trong cùng `revision`. Hình
    mới xếp `roof`, hay hình mái đổi vùng (NO-750), được đọc nét mái từ PDF (`_new_roof_lines`, NO-675); đọc hỏng
    không làm hỏng lượt lưu.

    Lỗi: 404 bộ; 409 `DRAWING_SET_CONFIRMED`/`DRAWING_SET_NOT_READY`; 422 `VALIDATION` `field` `body.views.<i>.<khoá>`
    hay `body.building.<nhóm>.<i>.levelRef`;
    409 `VERSION_CONFLICT` (`remoteChanges: []`) khi base cũ. Không ghi nhật ký (revision là dấu vết).
    """
    drawing_set = await load_set(db, project_id=project_id, set_id=set_id)
    _check_status(drawing_set)
    context = await _context(db, drawing_set)
    seen: set[str] = set()
    for index, edit in enumerate(body.views):
        _check_edit(index, edit, context, seen)
    if body.building is not None:
        _check_building(body.building, body.views)
    roof_lines = await _new_roof_lines(storage, body.views, context)
    digest = body_digest(body)
    claimed = await _claim_revision(db, set_id, base_version, principal.user_id, digest)
    if claimed is None:
        current = await load_set(db, project_id=project_id, set_id=set_id)
        _check_status(current)
        if (current.revision, current.last_writer_id, current.last_body_sha256) == (
            base_version + 1,
            principal.user_id,
            digest,
        ):
            return await set_wire(db, storage, current)
        raise VersionConflictError(current_version=current.revision, remote_changes=[])
    if body.name is not None:
        claimed.name = body.name
    if body.building is not None:
        decisions = Decisions.model_validate(body.building.model_dump())
        claimed.building = (claimed.building or {}) | {"decisions": decisions.model_dump(mode="json", by_alias=True)}
    await _rewrite_views(db, claimed, body.views, context, clock, roof_lines)
    return await set_wire(db, storage, claimed)
