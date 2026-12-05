"""`clear_layer` trên Postgres thật (NO-885): lượt xoá sạch lớp khi gỡ bản vẽ là một lượt ghi thường của người.

Bất biến: `revision` tăng đúng một, mọi thực thể và kích thước ra `__deleted__` dưới tên người gỡ (W18, W20), id thực
thể được trả, dòng đếm về 0; trục, gốc toạ độ và tỉ lệ giữ nguyên. Không có gì để xoá thì không ghi gì.
"""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.spatial_read.documents import load_document
from apps.api.spatial_read.tests._helpers import make_scene, other_session
from apps.api.spatial_write.tests._helpers import (
    DIMENSION_ID,
    ROOM_ID,
    WALL_ID,
    log_count,
    log_rows,
    make_dimension,
    make_room,
    owned_ids,
    reread,
    simple_layer,
    write,
)
from apps.api.spatial_write.writer import LayerWrite, clear_layer, write_layer
from packages.core.errors import AppError
from packages.db.models.projects import ProjectFloorSummary
from packages.domain.spatial import DELETED, Axis, Point
from packages.testing.fixtures.clock import FakeClock

SCALE = Decimal("10.000000")


def _axis(level_id: str) -> Axis:
    """Trục dọc `A` của người (G4b-17): dữ liệu màn Trục, không phải hình học của bản vẽ."""
    return Axis.model_validate(
        {
            "id": "A-TESTAXIS01",
            "levelId": level_id,
            "label": "A",
            "direction": "vertical",
            "line": {"start": {"x": 0, "y": 0}, "end": {"x": 0, "y": 10000}},
            "confidence": 1.0,
            "source": "human",
            "reviewed": True,
        }
    )


async def test_clear_layer_deletes_entities_and_dimensions_keeps_axes_and_scale(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], fake_clock: FakeClock
) -> None:
    """Tường, phòng, kích thước mất; trục, gốc, tỉ lệ còn; nhật ký `__deleted__` mang tên người gỡ; dòng đếm 0."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    level_id = floor.level_id
    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        layer=simple_layer(level_id, rooms=[make_room(level_id)]),
        scale=SCALE,
        dimensions=[make_dimension(level_id, refs=[WALL_ID])],
    )
    await write_layer(
        db_session,
        floor_pk=floor.pk,
        base_revision=1,
        body=LayerWrite(layer=None, scale_mm_per_px=None, axes=(_axis(level_id),), origin=Point(x=50, y=60)),
        actor_id=scene.owner.id,
        actor_name=scene.owner.name,
        clock=fake_clock,
        may_approve=True,
    )

    result = await clear_layer(db_session, floor_pk=floor.pk, actor_id=scene.owner.id, clock=fake_clock)
    await db_session.commit()

    assert (result.revision, result.applied, result.layer.entities()) == (3, True, ())
    async with other_session(db_sessionmaker) as session:
        document = await reread(session, floor.pk)
        assert (document.revision, document.layer.entities(), document.dimensions) == (3, (), ())
        assert (document.axes, document.origin, document.scale_mm_per_px) == (
            (_axis(level_id),),
            Point(x=50, y=60),
            SCALE,
        )
        cleared = [row for row in await log_rows(session, floor.pk) if row.revision == 3]
        assert {(row.entity_id, row.field) for row in cleared} >= {
            (WALL_ID, DELETED),
            (ROOM_ID, DELETED),
            (DIMENSION_ID, DELETED),
        }
        assert {(row.field, row.changed_by, row.changed_by_name) for row in cleared} == {
            (DELETED, scene.owner.id, scene.owner.name)
        }
        assert await owned_ids(session, scene.project.id) == set()
        summary = await session.execute(
            select(ProjectFloorSummary.walls_total).where(
                ProjectFloorSummary.project_id == scene.project.id, ProjectFloorSummary.floor_level_id == level_id
            )
        )
        assert summary.scalar_one() == 0


async def test_clear_layer_without_document_writes_nothing(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Tầng chưa từng có tài liệu: `applied=False`, bản ghi 0, không tạo dòng `floor_documents`."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]

    result = await clear_layer(db_session, floor_pk=floor.pk, actor_id=scene.owner.id, clock=fake_clock)

    assert (result.revision, result.applied, result.layer.entities()) == (0, False, ())
    assert await load_document(db_session, floor.pk) is None


async def test_clear_layer_on_empty_layer_keeps_revision(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lớp đã rỗng (gỡ lần hai sau khi tải bản mới hỏng): không tăng `revision`, không thêm dòng nhật ký."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, layer=simple_layer(floor.level_id))
    await clear_layer(db_session, floor_pk=floor.pk, actor_id=scene.owner.id, clock=fake_clock)
    before = await log_count(db_session, floor.pk)

    result = await clear_layer(db_session, floor_pk=floor.pk, actor_id=scene.owner.id, clock=fake_clock)

    assert (result.revision, result.applied) == (2, False)
    assert await log_count(db_session, floor.pk) == before


async def test_clear_layer_rejects_deleted_floor(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Tầng đã xoá mềm → 404 `resource:"floor"` từ khoá `floors` (bước 1 của `write_layer`)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    floor.deleted_at = fake_clock.now()
    await db_session.flush()

    with pytest.raises(AppError) as caught:
        await clear_layer(db_session, floor_pk=floor.pk, actor_id=scene.owner.id, clock=fake_clock)

    assert caught.value.code.status == 404
    assert caught.value.params["resource"] == "floor"
