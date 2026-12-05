"""Case của `drawings_remove_drawing` (BUG-59/60; G: C01 C06 C07 C08 C17; C16 miễn ở `cases.toml`).

Dịch vụ thật cho SQL, khoá và dòng đếm (K23): bản vẽ dựng bằng factory (`make_complete_upload` +
`make_drawing`), lượt chạy sống dựng bằng #5-#7 thật như test N53.
"""

from typing import Final

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawings.tests._helpers import Scene
from apps.api.drawings.tests._helpers import sync_bus_reset as sync_bus_reset
from apps.api.drawings.tests._upload_helpers import Stage, headers_of, make_stage, upload_png, upload_through
from packages.db.models.drawings import DrawingRow, PipelineRunRow
from packages.db.models.projects import ProjectFloorSummary
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawings import make_complete_upload, make_drawing, png_bytes
from packages.testing.factories.floors import make_floor
from packages.testing.factories.projects import make_project

MISSING_FLOOR: Final = "L-00000000000000000000000000"


def remove_path(project_id: str, level_id: str) -> str:
    """Đường gỡ bản vẽ của tầng."""
    return f"/api/projects/{project_id}/floors/{level_id}/drawing"


async def _with_drawing(db: AsyncSession, storage: LocalDiskStorage, stage: Stage) -> None:
    """Bản vẽ đang dùng cho tầng của sân khấu, kèm dòng đếm "có bản vẽ" như sau một lượt chạy xong."""
    upload = await make_complete_upload(
        db, storage, project=stage.scene.project, floor=stage.scene.floor, data=png_bytes(40, 30)
    )
    await make_drawing(db, storage, upload=upload, png=png_bytes(40, 30))
    summary = await db.execute(
        select(ProjectFloorSummary).where(
            ProjectFloorSummary.project_id == stage.project_id, ProjectFloorSummary.floor_level_id == stage.level_id
        )
    )
    row = summary.scalar_one()
    row.has_upload, row.pipeline_state = True, "completed"
    await db.commit()


async def _drawing_count(sessionmaker: async_sessionmaker[AsyncSession], stage: Stage) -> int:
    """Số dòng `drawings` của tầng (0 hay 1, `floor_pk` unique)."""
    async with sessionmaker() as session:
        stmt = select(DrawingRow.id).where(DrawingRow.floor_pk == stage.scene.floor.pk)
        return len((await session.execute(stmt)).all())


async def _summary(sessionmaker: async_sessionmaker[AsyncSession], stage: Stage) -> tuple[bool, str]:
    """`(has_upload, pipeline_state)` của dòng đếm tầng."""
    async with sessionmaker() as session:
        stmt = select(ProjectFloorSummary.has_upload, ProjectFloorSummary.pipeline_state).where(
            ProjectFloorSummary.project_id == stage.project_id, ProjectFloorSummary.floor_level_id == stage.level_id
        )
        has_upload, state = (await session.execute(stmt)).one()
        return has_upload, state


async def test_drawings_remove_drawing__C01(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
) -> None:
    """Tầng có bản vẽ → 204; dòng `drawings` mất, dòng đếm về "chưa có bản vẽ" (F5 không thấy lại — BUG-60)."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)

    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert response.status_code == 204, response.text
    assert await _drawing_count(db_sessionmaker, stage) == 0
    assert await _summary(db_sessionmaker, stage) == (False, "none")


async def test_drawings_remove_drawing__C17(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """204 không có thân; tầng đã trống gỡ lần nữa vẫn 204 (idempotent, bấm đôi không lỗi)."""
    stage = await make_stage(db_session)

    first = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    second = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert (first.status_code, first.content) == (204, b"")
    assert (second.status_code, second.content) == (204, b"")


async def test_drawings_remove_drawing__C06(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
) -> None:
    """Người ngoài dự án (kể cả admin hệ thống) → 404 `resource:"project"`, bản vẽ còn nguyên."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    outsider = await make_user(db_session, role="admin")
    await db_session.commit()

    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=headers_of(outsider))

    assert response.status_code == 404
    assert response.json()["resource"] == "project"
    assert await _drawing_count(db_sessionmaker, stage) == 1


async def test_drawings_remove_drawing__C07(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
) -> None:
    """Thành viên vai `viewer` (không có `floor.upload`) → 403, bản vẽ còn nguyên."""
    owner = await make_user(db_session)
    viewer = await make_user(db_session, role="viewer")
    project = await make_project(db_session, owner=owner, members=[viewer])
    floor = await make_floor(db_session, project=project, order=0)
    await db_session.commit()
    stage = Stage(scene=Scene(user=owner, project=project, floor=floor), headers=headers_of(owner))
    await _with_drawing(db_session, local_storage, stage)

    response = await api_client.delete(
        remove_path(project.id, floor.level_id), headers=headers_of(viewer, role="viewer")
    )

    assert response.status_code == 403
    assert await _drawing_count(db_sessionmaker, stage) == 1


async def test_drawings_remove_drawing__C08(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Tầng không có trong dự án → 404 `resource:"floor"`."""
    stage = await make_stage(db_session)

    response = await api_client.delete(remove_path(stage.project_id, MISSING_FLOOR), headers=stage.headers)

    assert response.status_code == 404
    assert response.json()["resource"] == "floor"


async def test_remove_cancels_the_live_run_so_the_worker_cannot_write_the_drawing_back(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    messaging_env: None,
    sync_bus_reset: None,
) -> None:
    """Lượt chạy `pending` của tầng thành `failed` `PIPELINE_CANCELLED`: kết quả nắn ảnh tới sau bị bỏ."""
    stage = await make_stage(db_session)
    upload_id, uploaded = await upload_through(api_client, stage, upload_png(900))
    assert uploaded.status_code == 200, uploaded.text

    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert response.status_code == 204, response.text
    async with db_sessionmaker() as session:
        stmt = select(PipelineRunRow.status, PipelineRunRow.error_code).where(PipelineRunRow.upload_id == upload_id)
        assert [tuple(row) for row in (await session.execute(stmt)).all()] == [("failed", "PIPELINE_CANCELLED")]
    assert await _summary(db_sessionmaker, stage) == (False, "none")
