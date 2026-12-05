"""Gỡ bản vẽ đang dùng của một tầng do người dùng bấm (BUG-59, BUG-60).

Trước đây không có lượt gỡ nào: màn Tải bản vẽ "Xoá bản vẽ" chỉ gỡ khỏi màn (F5 vẫn còn), còn
"Gán cho tầng khác" tải bản sang tầng mới mà tầng cũ vẫn giữ bản vẽ. Route này là nửa thiếu:
FE gọi nó cho tầng cũ.

Thứ tự trong một giao dịch: khoá `floors` (`get_floor(for_update=True)`) → huỷ mọi lượt chạy sống
của tầng (`cancel_upload_runs`, cùng thứ tự khoá `floors` → `pipeline_runs`) — không huỷ thì bước
nắn ảnh của worker `upsert_drawing` ghi lại chính bản vẽ vừa gỡ → gắn tỉ lệ chưa gắn trang vào trang
cũ (`bind_scale_page`, như khi thay bản vẽ: tỉ lệ người đặt hết hiệu lực) → xoá dòng `drawings` →
dòng đếm tầng về "chưa có bản vẽ". Idempotent: tầng đã trống vẫn 204. Không xoá object trong kho:
`uploads` và tệp gốc giữ nguyên cho N51/N7 như mọi lượt tải bị thay.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.drawings.drawings import bind_scale_page, current_drawing
from apps.api.drawings.runs import LIVE_RUN_STATUSES, cancel_upload_runs
from apps.api.floors.lookup import get_floor
from apps.api.projects.summaries import set_upload_state, touch_project
from packages.core.clock import Clock
from packages.core.error_codes import NOT_FOUND
from packages.db.models.drawings import PipelineRunRow


async def _live_upload_ids(db: AsyncSession, floor_pk: int) -> list[str]:
    """Id các lượt tải còn lượt chạy `pending|running` trên tầng, tăng dần (thường 0 hay 1)."""
    stmt = (
        select(PipelineRunRow.upload_id)
        .where(PipelineRunRow.floor_pk == floor_pk, PipelineRunRow.status.in_(LIVE_RUN_STATUSES))
        .distinct()
        .order_by(PipelineRunRow.upload_id)
    )
    return list((await db.execute(stmt)).scalars())


async def remove_floor_drawing(db: AsyncSession, *, project_id: str, level_id: str, clock: Clock) -> None:
    """Gỡ bản vẽ đang dùng của tầng `level_id`; tầng không có/đã xoá → 404 `resource:"floor"`."""
    floor = await get_floor(db, project_id=project_id, level_id=level_id, for_update=True)
    if floor is None:
        raise NOT_FOUND.error(resource="floor")
    # Lặp theo lượt tải vì `cancel_upload_runs` khoá và phát `Progress` theo từng lượt; tầng có
    # nhiều nhất vài lượt sống (#7 thay lượt cũ), nên đây không phải N+1 theo dữ liệu người dùng.
    for upload_id in await _live_upload_ids(db, floor.pk):
        await cancel_upload_runs(db, upload_id=upload_id, clock=clock)
    drawing = await current_drawing(db, floor.pk, for_update=True)
    if drawing is not None:
        await bind_scale_page(db, drawing)
        await db.delete(drawing)
        await db.flush()
    await set_upload_state(db, project_id=project_id, floor_level_id=level_id, has_upload=False, pipeline_state="none")
    await touch_project(db, project_id=project_id, clock=clock)
