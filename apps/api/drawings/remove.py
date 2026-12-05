"""Gỡ bản vẽ đang dùng của một tầng do người dùng bấm (BUG-59, BUG-60).

Trước đây không có lượt gỡ nào: màn Tải bản vẽ "Xoá bản vẽ" chỉ gỡ khỏi màn (F5 vẫn còn), còn
"Gán cho tầng khác" tải bản sang tầng mới mà tầng cũ vẫn giữ bản vẽ. Route này là nửa thiếu:
FE gọi nó cho tầng cũ.

Thứ tự trong một giao dịch: khoá `floors` (`get_floor(for_update=True)`) → huỷ mọi lượt chạy sống
của tầng (`cancel_upload_runs`, cùng thứ tự khoá `floors` → `pipeline_runs`) — không huỷ thì bước
nắn ảnh của worker `upsert_drawing` ghi lại chính bản vẽ vừa gỡ → đánh dấu `uploads.removed_at` cho
mọi lượt tải đã kết thúc của tầng: N7 bỏ qua chúng, N51 trả 404, nên "Xử lý lại" (N7 → N51) không đưa
bản vẽ vừa gỡ quay lại (review #184) → gắn tỉ lệ chưa gắn trang vào trang cũ (`bind_scale_page`, như
khi thay bản vẽ) → xoá dòng `drawings` → dòng đếm về "chưa có bản vẽ" → một dòng nhật ký
`floor.drawing_remove` nếu có gì bị gỡ. Lượt tải `receiving` không bị đánh dấu: #7 chốt nó sau lượt
gỡ thì đó là bản tải mới của tầng. Idempotent: tầng đã trống vẫn 204, không thêm dòng nhật ký. Không
xoá object trong kho. Lớp không gian (`floor_documents`) giữ nguyên: chờ chủ dự án quyết (NO-885).
"""

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.access.activity import record_activity
from apps.api.access.kinds import ActivityKind
from apps.api.core.auth import Principal
from apps.api.drawings.drawings import bind_scale_page, current_drawing
from apps.api.drawings.runs import LIVE_RUN_STATUSES, cancel_upload_runs
from apps.api.floors.lookup import get_floor
from apps.api.projects.summaries import set_upload_state, touch_project
from packages.core.clock import Clock
from packages.core.error_codes import NOT_FOUND
from packages.db.models.drawings import PipelineRunRow, UploadRow


async def _live_upload_ids(db: AsyncSession, floor_pk: int) -> list[str]:
    """Id các lượt tải còn lượt chạy `pending|running` trên tầng, tăng dần (thường 0 hay 1)."""
    stmt = (
        select(PipelineRunRow.upload_id)
        .where(PipelineRunRow.floor_pk == floor_pk, PipelineRunRow.status.in_(LIVE_RUN_STATUSES))
        .distinct()
        .order_by(PipelineRunRow.upload_id)
    )
    return list((await db.execute(stmt)).scalars())


async def _mark_uploads_removed(db: AsyncSession, floor_pk: int, clock: Clock) -> int:
    """Đặt `removed_at` cho lượt tải đã kết thúc, chưa gỡ của tầng; trả số dòng vừa đánh dấu."""
    stmt = (
        update(UploadRow)
        .where(UploadRow.floor_pk == floor_pk, UploadRow.status != "receiving", UploadRow.removed_at.is_(None))
        .values(removed_at=clock.now())
        .returning(UploadRow.id)
        .execution_options(synchronize_session=False)
    )
    return len((await db.execute(stmt)).all())


async def remove_floor_drawing(
    db: AsyncSession, *, project_id: str, level_id: str, principal: Principal, clock: Clock
) -> None:
    """Gỡ bản vẽ đang dùng của tầng `level_id`; tầng không có/đã xoá → 404 `resource:"floor"`."""
    floor = await get_floor(db, project_id=project_id, level_id=level_id, for_update=True)
    if floor is None:
        raise NOT_FOUND.error(resource="floor")
    # Lặp theo lượt tải vì `cancel_upload_runs` khoá và phát `Progress` theo từng lượt; tầng có
    # nhiều nhất vài lượt sống (#7 thay lượt cũ), nên đây không phải N+1 theo dữ liệu người dùng.
    for upload_id in await _live_upload_ids(db, floor.pk):
        await cancel_upload_runs(db, upload_id=upload_id, clock=clock)
    marked = await _mark_uploads_removed(db, floor.pk, clock)
    drawing = await current_drawing(db, floor.pk, for_update=True)
    if drawing is not None:
        await bind_scale_page(db, drawing)
        await db.delete(drawing)
        await db.flush()
    await set_upload_state(db, project_id=project_id, floor_level_id=level_id, has_upload=False, pipeline_state="none")
    await touch_project(db, project_id=project_id, clock=clock)
    if marked or drawing is not None:
        await record_activity(
            db,
            actor_id=principal.user_id,
            kind=ActivityKind.FLOOR_DRAWING_REMOVE,
            object_code=floor.level_id,
            object_label=floor.name,
            clock=clock,
            project_id=project_id,
        )
