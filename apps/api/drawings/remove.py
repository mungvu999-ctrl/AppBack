"""Gỡ bản vẽ đang dùng của một tầng do người dùng bấm (BUG-59, BUG-60), kèm xoá sạch lớp không gian (NO-885).

Trước đây không có lượt gỡ nào: màn Tải bản vẽ "Xoá bản vẽ" chỉ gỡ khỏi màn (F5 vẫn còn), còn
"Gán cho tầng khác" tải bản sang tầng mới mà tầng cũ vẫn giữ bản vẽ. Route này là nửa thiếu:
FE gọi nó cho tầng cũ.

Thứ tự trong một giao dịch: khoá `floors` (`get_floor(for_update=True)`) → đếm chỗ sửa tay sẽ mất, thiếu xác nhận thì
409 `MANUAL_EDITS_UNCONFIRMED` (`count`) trước mọi thay đổi → huỷ mọi lượt chạy sống của tầng (`cancel_upload_runs`) —
không huỷ thì bước nắn ảnh của worker `upsert_drawing` ghi lại chính bản vẽ vừa gỡ → đánh dấu `uploads.removed_at` cho
mọi lượt tải đã kết thúc: N7 bỏ qua chúng, N51 trả 404 (review #184) → gắn tỉ lệ chưa gắn trang vào trang cũ
(`bind_scale_page`) → xoá dòng `drawings` → xoá sạch lớp không gian (`clear_layer`: tường, phòng… dựng từ bản vẽ vừa gỡ,
kể cả mục người sửa/duyệt) → dòng đếm về "chưa có bản vẽ" → một dòng nhật ký `floor.drawing_remove`.

**Không hoàn tác được**: không chụp phiên bản trước khi xoá lớp, nên FE phải hỏi trước khi gỡ tầng có chỗ sửa tay. Lượt
tải `receiving` không bị đánh dấu: #7 chốt nó sau lượt gỡ thì đó là bản tải mới. Idempotent: tầng không còn gì để gỡ vẫn
204, không đụng lớp, không thêm dòng nhật ký. Không xoá object trong kho.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.access.activity import record_activity
from apps.api.access.kinds import ActivityKind
from apps.api.core.auth import Principal
from apps.api.drawings.drawings import bind_scale_page, current_drawing
from apps.api.drawings.errors import MANUAL_EDITS_UNCONFIRMED
from apps.api.drawings.runs import LIVE_RUN_STATUSES, cancel_upload_runs
from apps.api.floors.lookup import get_floor
from apps.api.projects.summaries import set_upload_state, touch_project
from apps.api.spatial_write.changes import manual_edit_count
from apps.api.spatial_write.writer import clear_layer
from packages.core.clock import Clock
from packages.core.error_codes import NOT_FOUND
from packages.db.models.drawings import DrawingRow, PipelineRunRow, UploadRow
from packages.db.models.floors import FloorRow


@dataclass(frozen=True, slots=True)
class _Instant:
    """Đồng hồ đứng ở một thời điểm: `removed_at` và `changed_at` của lượt xoá lớp phải **bằng** nhau.

    `since_drawing_removal` (spatial_write) lấy `max(removed_at)` làm mốc và loại dòng `changed_at <= mốc`; hai lần gọi
    đồng hồ thật lệch vài µs thì lượt xoá lớp lọt qua mốc, mọi tường của bản vẽ cũ thành bia mộ của người gỡ.
    """

    at: datetime

    def now(self) -> datetime:
        """Luôn đúng thời điểm đã chốt."""
        return self.at


def _removable_uploads() -> tuple[ColumnElement[bool], ...]:
    """Điều kiện lượt tải còn gỡ được: đã kết thúc (không `receiving`) và chưa gỡ."""
    return (UploadRow.status != "receiving", UploadRow.removed_at.is_(None))


async def _has_drawing_to_remove(db: AsyncSession, floor_pk: int) -> bool:
    """Tầng còn lượt tải gỡ được hay dòng `drawings` — đúng điều kiện để lượt gỡ đụng tới lớp không gian."""
    upload = exists().where(UploadRow.floor_pk == floor_pk, *_removable_uploads())
    drawing = exists().where(DrawingRow.floor_pk == floor_pk)
    return bool((await db.execute(select(upload | drawing))).scalar_one())


async def _manual_edits_at_stake(db: AsyncSession, floor_pk: int) -> int:
    """Số chỗ sửa tay lượt gỡ sẽ xoá; 0 khi tầng không còn gì để gỡ (lượt gỡ khi đó không đụng lớp)."""
    if not await _has_drawing_to_remove(db, floor_pk):
        return 0
    return await manual_edit_count(db, floor_pk=floor_pk)


async def _live_floor(db: AsyncSession, project_id: str, level_id: str, *, for_update: bool) -> FloorRow:
    """Tầng sống của dự án; không có/đã xoá → 404 `resource:"floor"`."""
    floor = await get_floor(db, project_id=project_id, level_id=level_id, for_update=for_update)
    if floor is None:
        raise NOT_FOUND.error(resource="floor")
    return floor


async def removal_preview(db: AsyncSession, *, project_id: str, level_id: str) -> int:
    """Số chỗ sửa tay sẽ mất nếu gỡ bản vẽ tầng `level_id` ngay lúc này — FE hỏi xác nhận khi số này > 0.

    Chỉ đọc, không khoá: số có thể tăng trước lượt gỡ, nên lượt gỡ đếm lại dưới khoá và so với số người đã đồng ý.
    """
    floor = await _live_floor(db, project_id, level_id, for_update=False)
    return await _manual_edits_at_stake(db, floor.pk)


async def _live_upload_ids(db: AsyncSession, floor_pk: int) -> list[str]:
    """Id các lượt tải còn lượt chạy `pending|running` trên tầng, tăng dần (thường 0 hay 1)."""
    stmt = (
        select(PipelineRunRow.upload_id)
        .where(PipelineRunRow.floor_pk == floor_pk, PipelineRunRow.status.in_(LIVE_RUN_STATUSES))
        .distinct()
        .order_by(PipelineRunRow.upload_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _mark_uploads_removed(db: AsyncSession, floor_pk: int, at: datetime) -> int:
    """Đặt `removed_at = at` cho lượt tải đã kết thúc, chưa gỡ của tầng; trả số dòng vừa đánh dấu."""
    stmt = (
        update(UploadRow)
        .where(UploadRow.floor_pk == floor_pk, *_removable_uploads())
        .values(removed_at=at)
        .returning(UploadRow.id)
        .execution_options(synchronize_session=False)
    )
    return len((await db.execute(stmt)).all())


async def remove_floor_drawing(
    db: AsyncSession,
    *,
    project_id: str,
    level_id: str,
    acknowledged_edits: int | None,
    principal: Principal,
    clock: Clock,
) -> None:
    """Gỡ bản vẽ đang dùng của tầng `level_id` và xoá sạch lớp không gian của nó — **không hoàn tác được**.

    `acknowledged_edits`: số chỗ sửa tay người dùng đã đồng ý bỏ (vắng = 0). Số đếm dưới khoá lớn hơn → 409
    `MANUAL_EDITS_UNCONFIRMED` kèm `count` mới, không gì bị đổi. Tầng không có/đã xoá → 404 `resource:"floor"`.
    """
    floor = await _live_floor(db, project_id, level_id, for_update=True)
    at_stake = await _manual_edits_at_stake(db, floor.pk)
    if at_stake > (acknowledged_edits or 0):
        raise MANUAL_EDITS_UNCONFIRMED.error(count=at_stake)
    instant = _Instant(clock.now())
    # Lặp theo lượt tải vì `cancel_upload_runs` khoá và phát `Progress` theo từng lượt; tầng có
    # nhiều nhất vài lượt sống (#7 thay lượt cũ), nên đây không phải N+1 theo dữ liệu người dùng.
    for upload_id in await _live_upload_ids(db, floor.pk):
        await cancel_upload_runs(db, upload_id=upload_id, clock=instant)
    marked = await _mark_uploads_removed(db, floor.pk, instant.at)
    drawing = await current_drawing(db, floor.pk, for_update=True)
    if drawing is not None:
        await bind_scale_page(db, drawing)
        await db.delete(drawing)
        await db.flush()
    if marked or drawing is not None:
        # Lớp trước dòng đếm: `clear_layer` khoá `floor_documents` rồi mới tới `project_floor_summaries`, `projects`
        # (BE-00 §7 — `touch_project` là lời khoá mới cuối cùng).
        await clear_layer(db, floor_pk=floor.pk, actor_id=principal.user_id, clock=instant)
        await record_activity(
            db,
            actor_id=principal.user_id,
            kind=ActivityKind.FLOOR_DRAWING_REMOVE,
            object_code=floor.level_id,
            object_label=floor.name,
            clock=instant,
            project_id=project_id,
        )
    await set_upload_state(db, project_id=project_id, floor_level_id=level_id, has_upload=False, pipeline_state="none")
    await touch_project(db, project_id=project_id, clock=instant)
