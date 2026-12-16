"""Case của `drawings_remove_drawing` (BUG-59/60; G +ngoài: C01 C06 C07 C08 C17, C18, C10; C16 miễn ở `cases.toml`).

Dịch vụ thật cho SQL, khoá và dòng đếm (K23): bản vẽ dựng bằng factory (`make_complete_upload` +
`make_drawing`), lượt chạy sống dựng bằng #5-#7 thật như test N53. "Gỡ phải bền" (review #184): sau
khi gỡ, N7 không còn mục của tầng và N51 trên lượt tải cũ → 404, nên "Xử lý lại" không đưa bản vẽ về.
"""

from typing import Final

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.access.kinds import ActivityKind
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
from packages.testing.fixtures.access import activity_rows

MISSING_FLOOR: Final = "L-00000000000000000000000000"
CANCELLED: Final = "PIPELINE_CANCELLED"


def remove_path(project_id: str, level_id: str) -> str:
    """Đường gỡ bản vẽ của tầng."""
    return f"/api/projects/{project_id}/floors/{level_id}/drawing"


def latest_path(project_id: str) -> str:
    """Đường N7."""
    return f"/api/projects/{project_id}/drawings/uploads/latest"


def rerun_path(project_id: str, upload_id: str) -> str:
    """Đường N51."""
    return f"/api/projects/{project_id}/drawings/uploads/{upload_id}/rerun"


async def _processed_upload(
    client: httpx.AsyncClient, stage: Stage, sessionmaker: async_sessionmaker[AsyncSession]
) -> str:
    """#5-#7 cho một PNG rồi đánh `completed` lượt chạy (giả pipeline đã xong, không cần worker); trả `upload_id`."""
    upload_id, response = await upload_through(client, stage, upload_png(900))
    assert response.status_code == 200, response.text
    async with sessionmaker() as session:
        await session.execute(
            update(PipelineRunRow).where(PipelineRunRow.upload_id == upload_id).values(status="completed")
        )
        await session.commit()
    return upload_id


async def _latest(client: httpx.AsyncClient, stage: Stage) -> list[tuple[str, str]]:
    """`(floorId, uploadId)` các mục N7 của dự án."""
    response = await client.get(latest_path(stage.project_id), headers=stage.headers)
    assert response.status_code == 200, response.text
    return [(item["floorId"], item["uploadId"]) for item in response.json()["items"]]


async def _runs(sessionmaker: async_sessionmaker[AsyncSession], upload_id: str) -> list[tuple[str, str | None]]:
    """`(status, error_code)` các lượt chạy của lượt tải, cũ trước."""
    async with sessionmaker() as session:
        stmt = (
            select(PipelineRunRow.status, PipelineRunRow.error_code)
            .where(PipelineRunRow.upload_id == upload_id)
            .order_by(PipelineRunRow.created_at, PipelineRunRow.id)
        )
        return [(status, code) for status, code in (await session.execute(stmt)).all()]


async def _second_floor(db: AsyncSession, stage: Stage) -> Stage:
    """Tầng thứ hai cùng dự án, cùng chủ — tầng đích của "Gán cho tầng khác"."""
    floor = await make_floor(db, project=stage.scene.project, order=1)
    await db.commit()
    return Stage(scene=Scene(user=stage.scene.user, project=stage.scene.project, floor=floor), headers=stage.headers)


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


async def test_drawings_remove_drawing__C18(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
) -> None:
    """Một dòng `floor.drawing_remove` (actor từ token, mã tầng); gỡ lần nữa khi tầng đã trống không thêm dòng."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)

    first = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    second = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert (first.status_code, second.status_code) == (204, 204)
    rows = await activity_rows(db_sessionmaker, actor_id=stage.scene.user.id, kind=ActivityKind.FLOOR_DRAWING_REMOVE)
    assert [(row.object_code, row.object_label, row.project_id) for row in rows] == [
        (stage.level_id, stage.scene.floor.name, stage.project_id)
    ]


async def test_drawings_remove_drawing__C10_same_key_replays(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    messaging_env: None,
    sync_bus_reset: None,
) -> None:
    """Lặp `Idempotency-Key` → cùng 204; lượt chạy huỷ đúng một lần, đúng một dòng nhật ký."""
    stage = await make_stage(db_session)
    upload_id, uploaded = await upload_through(api_client, stage, upload_png(900))
    assert uploaded.status_code == 200, uploaded.text

    headers = {**stage.headers, "Idempotency-Key": "qa2-remove-once"}
    first = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=headers)
    second = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=headers)

    assert (first.status_code, first.content) == (204, b""), first.text
    assert (second.status_code, second.content) == (204, b""), second.text
    assert await _runs(db_sessionmaker, upload_id) == [("failed", CANCELLED)]
    rows = await activity_rows(db_sessionmaker, kind=ActivityKind.FLOOR_DRAWING_REMOVE)
    assert len(rows) == 1


async def test_drawings_remove_drawing__C10_double_click_without_key(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    messaging_env: None,
    sync_bus_reset: None,
) -> None:
    """Bấm đôi **không** khoá → cả hai 204; lượt sau không huỷ lại, không ghi thêm nhật ký."""
    stage = await make_stage(db_session)
    upload_id, uploaded = await upload_through(api_client, stage, upload_png(900))
    assert uploaded.status_code == 200, uploaded.text

    first = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    second = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert (first.status_code, second.status_code) == (204, 204)
    assert await _runs(db_sessionmaker, upload_id) == [("failed", CANCELLED)]
    rows = await activity_rows(db_sessionmaker, kind=ActivityKind.FLOOR_DRAWING_REMOVE)
    assert len(rows) == 1


async def test_removed_drawing_does_not_come_back_through_latest_and_rerun(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    sync_bus_reset: None,
) -> None:
    """Gán cho tầng khác: tải lên B, gỡ A → N7 chỉ còn B; N51 trên lượt tải cũ của A → 404, không lượt chạy mới."""
    stage = await make_stage(db_session)
    target = await _second_floor(db_session, stage)
    old_id = await _processed_upload(api_client, stage, db_sessionmaker)
    new_id = await _processed_upload(api_client, target, db_sessionmaker)

    removed = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert removed.status_code == 204, removed.text
    assert await _latest(api_client, stage) == [(target.level_id, new_id)]
    rerun = await api_client.post(rerun_path(stage.project_id, old_id), headers=stage.headers)
    assert rerun.status_code == 404, rerun.text
    assert rerun.json()["resource"] == "upload"
    assert await _runs(db_sessionmaker, old_id) == [("completed", None)]
    assert await _drawing_count(db_sessionmaker, stage) == 0


async def test_upload_after_removal_is_listed_and_rerunnable(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    sync_bus_reset: None,
) -> None:
    """Tải bản mới lên tầng sau khi gỡ → N7 liệt kê bản mới và N51 chạy lại được nó (200 `pending`)."""
    stage = await make_stage(db_session)
    await _processed_upload(api_client, stage, db_sessionmaker)
    removed = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    assert removed.status_code == 204, removed.text

    new_id = await _processed_upload(api_client, stage, db_sessionmaker)

    assert await _latest(api_client, stage) == [(stage.level_id, new_id)]
    rerun = await api_client.post(rerun_path(stage.project_id, new_id), headers=stage.headers)
    assert rerun.status_code == 200, rerun.text
    assert rerun.json()["status"] == "pending"
    assert await _runs(db_sessionmaker, new_id) == [("completed", None), ("pending", None)]
