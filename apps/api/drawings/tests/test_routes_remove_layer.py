"""Gỡ bản vẽ xoá sạch lớp không gian của tầng, có xác nhận chỗ sửa tay (NO-885).

`drawings_read_removal` (Đ: C01 C06 C08, cộng viewer 403) trả số chỗ sửa tay sẽ mất; `drawings_remove_drawing` nhận
`?manualEditCount=` (C02) và từ chối 409 `MANUAL_EDITS_UNCONFIRMED` kèm `count` khi số đồng ý nhỏ hơn số đếm dưới khoá.
Dịch vụ thật cho SQL, khoá, nhật ký thay đổi (K23): lớp dựng bằng `write_layer` thật (người) hay factory (pipeline).
"""

from datetime import timedelta
from typing import Any, Final

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawings.tests._helpers import Scene
from apps.api.drawings.tests._upload_helpers import Stage, headers_of, make_stage
from apps.api.spatial_read.documents import load_document
from apps.api.spatial_write.tests._helpers import make_wall, simple_layer
from apps.api.spatial_write.writer import LayerWrite, write_layer
from packages.core.errors import SYSTEM_PIPELINE
from packages.db.models.drawings import DrawingRow
from packages.db.models.spatial import FloorChangeLogRow
from packages.domain.spatial import DELETED, FieldChange
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawings import make_complete_upload, make_drawing, png_bytes
from packages.testing.factories.floors import make_floor
from packages.testing.factories.projects import make_project
from packages.testing.factories.spatial import make_change_rows, make_floor_document
from packages.testing.fixtures.clock import FakeClock

MISSING_FLOOR: Final = "L-00000000000000000000000000"
AI_WALL: Final = "W-AIWALL00001"


def removal_path(project_id: str, level_id: str) -> str:
    """Đường xem trước lượt gỡ."""
    return f"/api/projects/{project_id}/floors/{level_id}/drawing/removal"


def remove_path(project_id: str, level_id: str, **query: Any) -> str:
    """Đường gỡ bản vẽ, kèm query (ví dụ `manualEditCount`)."""
    suffix = "&".join(f"{key}={value}" for key, value in query.items())
    return f"/api/projects/{project_id}/floors/{level_id}/drawing" + (f"?{suffix}" if suffix else "")


async def _with_drawing(db: AsyncSession, storage: LocalDiskStorage, stage: Stage) -> None:
    """Bản vẽ đang dùng của tầng (lượt tải `complete` + dòng `drawings`)."""
    upload = await make_complete_upload(
        db, storage, project=stage.scene.project, floor=stage.scene.floor, data=png_bytes(40, 30)
    )
    await make_drawing(db, storage, upload=upload, png=png_bytes(40, 30))
    await db.commit()


async def _human_wall(db: AsyncSession, stage: Stage, clock: FakeClock) -> None:
    """Một tường người vẽ qua `write_layer` thật: một chỗ sửa tay (tường + bốn đầu tường).

    Ghi bằng đồng hồ của app (`fake_clock`) rồi tiến một giây: lượt gỡ sau đó nằm sau lượt sửa, như ngoài đời.
    """
    user = stage.scene.user
    await write_layer(
        db,
        floor_pk=stage.scene.floor.pk,
        base_revision=0,
        body=LayerWrite(layer=simple_layer(stage.level_id), scale_mm_per_px=None),
        actor_id=user.id,
        actor_name=user.name,
        clock=clock,
    )
    await db.commit()
    clock.advance(timedelta(seconds=1))


async def _ai_wall(db: AsyncSession, stage: Stage, clock: FakeClock) -> None:
    """Một tường AI của pipeline: tài liệu + dòng nhật ký `system:pipeline`, không chỗ sửa tay (đồng hồ như trên)."""
    floor = stage.scene.floor
    layer = simple_layer(stage.level_id, walls=[make_wall(stage.level_id, entity_id=AI_WALL)])
    await make_floor_document(db, floor_pk=floor.pk, layer=layer, revision=1, clock=clock)
    changes = [FieldChange(AI_WALL, "wall", "thickness_mm", 200)]
    await make_change_rows(
        db,
        floor_pk=floor.pk,
        revision=1,
        changes=changes,
        changed_by=SYSTEM_PIPELINE,
        changed_by_name="AI",
        clock=clock,
    )
    await db.commit()
    clock.advance(timedelta(seconds=1))


async def _layer_state(sessionmaker: async_sessionmaker[AsyncSession], stage: Stage) -> tuple[int, int]:
    """`(revision, số thực thể)` của tài liệu tầng, đọc bằng session khác."""
    async with sessionmaker() as session:
        document = await load_document(session, stage.scene.floor.pk)
        assert document is not None
        return document.revision, len(document.layer.entities())


async def _drawing_count(sessionmaker: async_sessionmaker[AsyncSession], stage: Stage) -> int:
    """Số dòng `drawings` của tầng."""
    async with sessionmaker() as session:
        stmt = select(DrawingRow.id).where(DrawingRow.floor_pk == stage.scene.floor.pk)
        return len((await session.execute(stmt)).all())


async def _preview(client: httpx.AsyncClient, stage: Stage) -> int:
    """`manualEditCount` của N xem trước; khẳng định 200 và thân đúng một khoá."""
    response = await client.get(removal_path(stage.project_id, stage.level_id), headers=stage.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"manualEditCount"}
    return int(body["manualEditCount"])


async def test_drawings_read_removal__C01(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Tầng có bản vẽ và một tường người vẽ → `{"manualEditCount": 1}`; chỉ đọc, không đổi gì."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    await _human_wall(db_session, stage, fake_clock)

    assert await _preview(api_client, stage) == 1
    assert await _preview(api_client, stage) == 1


async def test_drawings_read_removal__C06(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Người ngoài dự án (kể cả admin hệ thống) → 404 `resource:"project"`."""
    stage = await make_stage(db_session)
    outsider = await make_user(db_session, role="admin")
    await db_session.commit()

    response = await api_client.get(removal_path(stage.project_id, stage.level_id), headers=headers_of(outsider))

    assert response.status_code == 404
    assert response.json()["resource"] == "project"


async def test_drawings_read_removal__C07(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Viewer (không có `floor.upload`, không gỡ được) → 403."""
    owner = await make_user(db_session)
    viewer = await make_user(db_session, role="viewer")
    project = await make_project(db_session, owner=owner, members=[viewer])
    floor = await make_floor(db_session, project=project, order=0)
    await db_session.commit()

    response = await api_client.get(removal_path(project.id, floor.level_id), headers=headers_of(viewer, role="viewer"))

    assert response.status_code == 403


async def test_drawings_read_removal__C08(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Tầng không có trong dự án → 404 `resource:"floor"`."""
    stage = await make_stage(db_session)

    response = await api_client.get(removal_path(stage.project_id, MISSING_FLOOR), headers=stage.headers)

    assert response.status_code == 404
    assert response.json()["resource"] == "floor"


@pytest.mark.parametrize("value", ["-1", "2147483648", "abc", "1.5"])
async def test_drawings_remove_drawing__C02(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    value: str,
) -> None:
    """`manualEditCount` âm, quá int32, không phải số nguyên → 422 `VALIDATION`; bản vẽ còn nguyên."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)

    response = await api_client.delete(
        remove_path(stage.project_id, stage.level_id, manualEditCount=value), headers=stage.headers
    )

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION"
    assert await _drawing_count(db_sessionmaker, stage) == 1


async def test_remove_with_manual_edits_needs_confirmation(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
) -> None:
    """Thiếu xác nhận hay xác nhận ít hơn → 409 `MANUAL_EDITS_UNCONFIRMED` `count: 1`; bản vẽ và lớp còn nguyên."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    await _human_wall(db_session, stage, fake_clock)

    missing = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    too_few = await api_client.delete(
        remove_path(stage.project_id, stage.level_id, manualEditCount=0), headers=stage.headers
    )

    for response in (missing, too_few):
        assert response.status_code == 409, response.text
        body = response.json()
        assert (body["code"], body["count"]) == ("MANUAL_EDITS_UNCONFIRMED", 1)
    assert await _drawing_count(db_sessionmaker, stage) == 1
    assert await _layer_state(db_sessionmaker, stage) == (1, 1)


async def test_remove_with_confirmation_clears_the_layer(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
) -> None:
    """Xác nhận đủ → 204: lớp rỗng ở bản ghi mới, nhật ký `__deleted__` dưới tên người gỡ, xem trước về 0."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    await _human_wall(db_session, stage, fake_clock)

    response = await api_client.delete(
        remove_path(stage.project_id, stage.level_id, manualEditCount=1), headers=stage.headers
    )

    assert response.status_code == 204, response.text
    assert await _drawing_count(db_sessionmaker, stage) == 0
    assert await _layer_state(db_sessionmaker, stage) == (2, 0)
    async with db_sessionmaker() as session:
        stmt = select(FloorChangeLogRow.field, FloorChangeLogRow.changed_by).where(
            FloorChangeLogRow.floor_pk == stage.scene.floor.pk, FloorChangeLogRow.revision == 2
        )
        assert set((await session.execute(stmt)).all()) == {(DELETED, stage.scene.user.id)}
    assert await _preview(api_client, stage) == 0


async def test_remove_ai_only_layer_needs_no_confirmation(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
) -> None:
    """Lớp chỉ có kết quả AI: xem trước 0, DELETE không tham số → 204 và tường AI của bản vẽ cũ mất (NO-885)."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    await _ai_wall(db_session, stage, fake_clock)

    assert await _preview(api_client, stage) == 0
    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert response.status_code == 204, response.text
    assert await _layer_state(db_sessionmaker, stage) == (2, 0)


async def test_remove_without_drawing_keeps_hand_drawn_layer(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    fake_clock: FakeClock,
) -> None:
    """Tầng vẽ tay, chưa từng có bản vẽ: xem trước 0, gỡ → 204 mà lớp của người còn nguyên (không có gì để gỡ)."""
    stage = await make_stage(db_session)
    await _human_wall(db_session, stage, fake_clock)

    assert await _preview(api_client, stage) == 0
    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert response.status_code == 204, response.text
    assert await _layer_state(db_sessionmaker, stage) == (1, 1)


async def test_new_drawing_after_removal_starts_with_no_manual_edits(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
) -> None:
    """Lượt xoá sạch ghi tên người gỡ nhưng nằm đúng mốc gỡ: bản vẽ mới tải sau đó xem trước 0, không đòi xác nhận."""
    stage = await make_stage(db_session)
    await _with_drawing(db_session, local_storage, stage)
    await _human_wall(db_session, stage, fake_clock)
    removed = await api_client.delete(
        remove_path(stage.project_id, stage.level_id, manualEditCount=1), headers=stage.headers
    )
    assert removed.status_code == 204, removed.text

    await _with_drawing(db_session, local_storage, stage)

    assert await _preview(api_client, stage) == 0
    again = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)
    assert again.status_code == 204, again.text
    assert await _layer_state(db_sessionmaker, stage) == (2, 0)


async def test_remove_confirmation_is_per_floor(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Chỗ sửa tay của tầng khác không tính: tầng chỉ có bản vẽ gỡ không cần xác nhận."""
    stage = await make_stage(db_session)
    other_floor = await make_floor(db_session, project=stage.scene.project, order=1)
    await db_session.commit()
    other = Stage(
        scene=Scene(user=stage.scene.user, project=stage.scene.project, floor=other_floor), headers=stage.headers
    )
    await _human_wall(db_session, other, fake_clock)
    await _with_drawing(db_session, local_storage, stage)

    response = await api_client.delete(remove_path(stage.project_id, stage.level_id), headers=stage.headers)

    assert response.status_code == 204, response.text
