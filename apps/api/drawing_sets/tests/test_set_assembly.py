"""Tác vụ ráp nhà `drawing_set.assemble` (NHA-07a, thiết kế §2.E, luật M-01/04/11/12/15/16) — J01, J06.

Postgres thật: gọi lõi `assemble_sets` với sessionmaker của test. Bộ `confirmed` được dựng thẳng bằng factory (bản
đóng băng `building.confirmed` đúng hình dạng N60 ghi), pipeline không chạy: tài liệu tầng và dòng lượt chạy được
đặt sẵn như sau khi pipeline xong. Người dùng ghi bằng `write_layer` thật (đường #35).
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets import assembly, jobs
from apps.api.drawing_sets.assembly import assemble_sets, build_roof, frozen_proposal
from apps.api.spatial_read.documents import FloorDocument, load_document
from apps.api.spatial_write.tests._helpers import log_rows, make_wall, write
from apps.api.versions.snapshots import record_version
from packages.core.clock import Clock, SystemClock
from packages.core.errors import SYSTEM_PIPELINE, VersionConflictError
from packages.core.ids import new_id
from packages.db.engine import GATE_CONNECT_TIMEOUT_S, create_engine, create_sessionmaker
from packages.db.models.auth import User
from packages.db.models.drawing_sets import DrawingSetRow
from packages.db.models.drawings import PipelineRunRow, UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.projects import Project
from packages.db.settings import DatabaseSettings, reset_database_settings_cache
from packages.domain.drawing_set.assembly import roof_id
from packages.domain.drawing_set.building import BuildingProposal, LevelSpec, Measured, RoofSpec
from packages.domain.spatial.model import Point, Roof, Room, Segment, SpatialLayer
from packages.messaging.schedules import schedule_entries
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawing_sets import make_drawing_set, make_set_file, make_set_view
from packages.testing.factories.drawings import make_upload
from packages.testing.factories.floors import make_floor
from packages.testing.factories.pipeline_orchestrate import make_run_pins
from packages.testing.factories.projects import make_project
from packages.testing.factories.spatial import make_floor_document
from packages.testing.fixtures.clock import FakeClock

Maker = async_sessionmaker[AsyncSession]
HUMAN_ROOF = "RF-HUMAN00001"
LEVEL = "L-0000000001"
RECT = ((0, 0), (8000, 0), (8000, 6000), (0, 6000))
WIDER = ((0, 0), (9500, 0), (9500, 6000), (0, 6000))
L_SHAPE = ((0, 0), (8000, 0), (8000, 3000), (4000, 3000), (4000, 9000), (0, 9000))


@dataclass(frozen=True)
class _Plan:
    """Một tầng của bộ thử: đường bao phòng, dạng mái đã duyệt, trạng thái và mã quality của lượt chạy."""

    outline: Sequence[tuple[int, int]] = RECT
    form: str = "gable"
    run_status: str = "completed"
    checks: tuple[str, ...] = ()
    roof: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class _Floor:
    """Tầng đã dựng: hình mặt bằng đại diện (`levelRef`) và dòng tầng."""

    view_id: str
    row: FloorRow


@dataclass(frozen=True)
class _House:
    """Bộ `confirmed` đã commit, chủ dự án và các tầng theo thứ tự `plans`."""

    set_id: str
    project: Project
    user: User
    floors: tuple[_Floor, ...]


def _measured(value: float | str, source: str = "plan") -> Measured:
    """Một giá trị đo, độ tin 0,8."""
    return Measured.model_validate({"value": value, "confidence": 0.8, "source": source})


def _room(
    level_id: str,
    outline: Sequence[tuple[int, int]],
    *,
    usage: str = "bedroom",
    suffix: str = "1",
    name: str = "Phòng",
) -> Room:
    """Một phòng AI chưa duyệt theo đường bao cho trước."""
    return Room.model_validate(
        {
            "id": f"R-TESTROOM0{suffix}",
            "levelId": level_id,
            "name": name,
            "usage": usage,
            "outline": [{"x": x, "y": y} for x, y in outline],
            "areaM2": 0.0,
            "wallIds": [],
            "confidence": 0.8,
            "source": "ai",
            "reviewed": False,
        }
    )


def _layer(level_id: str, *rooms: Room, wall_id: str = "W-TESTWALL01") -> SpatialLayer:
    """Lớp một tường dày 200 mm và các phòng cho trước."""
    return SpatialLayer(walls=(make_wall(level_id, entity_id=wall_id),), openings=(), rooms=rooms, furniture=())


def _spec(view_id: str, plan: _Plan) -> RoofSpec:
    """`RoofSpec` đã duyệt của một tầng: 30°, diềm ở đỉnh tường 3000, độ đua 300 (mái bằng: 0)."""
    values: dict[str, Any] = {
        "level_ref": view_id,
        "form": _measured(plan.form),
        "pitch_deg": _measured(30.0),
        "quarter_turns": _measured(0, "convention"),
        "eave_elevation_mm": _measured(3000),
        "overhang_mm": _measured(0 if plan.form == "flat" else 300, "convention"),
    }
    return RoofSpec(**(values | dict(plan.roof)))


def _frozen(specs: Sequence[RoofSpec]) -> dict[str, Any]:
    """`building` như N60 ghi: bản đề xuất đóng băng mang các mái `specs`."""
    proposal = BuildingProposal(
        unit_system=_measured("metric"),
        floors=(),
        levels=tuple(
            LevelSpec(level_ref=spec.level_ref, elevation_mm=_measured(0), height_mm=_measured(3000)) for spec in specs
        ),
        roofs=tuple(specs),
        conflicts=(),
        violations=(),
    )
    return {"confirmed": {"schemaVersion": 1, "proposal": proposal.model_dump(mode="json", by_alias=True)}}


async def _add_run(db: AsyncSession, upload_id: str, floor_pk: int, plan: _Plan) -> str:
    """Một lượt chạy của tầng ở trạng thái `plan.run_status`, kèm mã quality nếu có."""
    run = PipelineRunRow(
        id=new_id("run", SystemClock()),
        upload_id=upload_id,
        floor_pk=floor_pk,
        status=plan.run_status,
        current_step="qualityCheck",
        progress_percent=100,
    )
    db.add(run)
    await db.flush()
    if plan.checks:
        await make_run_pins(db, run_id=run.id, quality_summary={"criticalChecks": list(plan.checks)})
    return run.id


async def _house(maker: Maker, clock: Clock, *plans: _Plan, **set_overrides: Any) -> _House:
    """Bộ `confirmed` với mỗi `plan` một tầng: tài liệu tầng (phòng theo `outline`), lượt tải, lượt chạy, hình có đích.

    `set_overrides` ghi đè cột của bộ (trạng thái, `building`, `deleted_at`…).
    """
    plans = plans or (_Plan(),)
    async with maker() as db:
        user = await make_user(db)
        project = await make_project(db, owner=user)
        drawing_set = await make_drawing_set(db, project=project, status="confirmed")
        file = await make_set_file(db, drawing_set=drawing_set, status="complete")
        floors: list[_Floor] = []
        for ord_, plan in enumerate(plans):
            floor = await make_floor(db, project=project)
            # id thực thể là duy nhất trong cả dự án (`floor_entity_ids`), nên mỗi tầng một hậu tố
            room = _room(floor.level_id, plan.outline, suffix=str(ord_ + 1))
            layer = _layer(floor.level_id, room, wall_id=f"W-TESTWALL1{ord_}")
            await make_floor_document(db, floor_pk=floor.pk, layer=layer, revision=1, clock=clock)
            upload = await make_upload(db, project=project, floor=floor, status="complete")
            await _add_run(db, upload.id, floor.pk, plan)
            view = await make_set_view(
                db,
                file=file,
                ord=ord_,
                kind="plan",
                kind_confidence=1.0,
                target_mode="newFloor",
                new_floor_id=floor.level_id,
                new_floor_name="Tầng",
                upload_id=upload.id,
            )
            floors.append(_Floor(view.id, floor))
        drawing_set.building = _frozen([_spec(item.view_id, plan) for item, plan in zip(floors, plans, strict=True)])
        for column, value in set_overrides.items():
            setattr(drawing_set, column, value)
        await db.commit()
        return _House(drawing_set.id, project, user, tuple(floors))


async def _document(maker: Maker, floor: _Floor) -> FloorDocument:
    """Tài liệu tầng đọc lại bằng session mới."""
    async with maker() as db:
        document = await load_document(db, floor.row.pk)
    assert document is not None
    return document


async def _assembly(maker: Maker, house: _House) -> dict[str, Any]:
    """`building.assembly` của bộ đọc lại bằng session mới (rỗng khi chưa ráp)."""
    async with maker() as db:
        building = (await db.execute(select(DrawingSetRow.building).where(DrawingSetRow.id == house.set_id))).scalar()
    return dict((building or {}).get("assembly") or {})


async def _human_write(maker: Maker, house: _House, floor: _Floor, clock: FakeClock, **changes: Any) -> None:
    """Người dùng ghi lớp của tầng (đường #35) với các danh sách trong `changes` thay cho lớp đang có."""
    document = await _document(maker, floor)
    async with maker() as db:
        await write(
            db,
            floor=floor.row,
            actor=house.user,
            clock=clock,
            base_revision=document.revision,
            layer=document.layer.model_copy(update=changes),
        )
        await db.commit()


def _hand_drawn(level_id: str) -> Roof:
    """Một mái do người vẽ, chưa duyệt."""
    return Roof(
        id=HUMAN_ROOF, level_id=level_id, nodes=({"type": "roof"},), confidence=1.0, source="human", reviewed=False
    )


# ---------------------------------------------------------------- drawing_set.assemble
async def test_assemble_drawing_sets__J01(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Pipeline của tầng xong → tầng có đúng một mái AI chưa duyệt, id tất định, và kết quả ráp `BUILT` được lưu."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})

    document = await _document(db_sessionmaker, floor)
    (roof,) = document.layer.roofs
    assert (roof.id, roof.source, roof.reviewed, roof.edited) == (roof_id(floor.row.pk), "ai", False, False)
    assert (roof.level_id, roof.confidence) == (floor.row.level_id, 0.8)
    kinds = [(node["type"], node.get("roofType")) for node in roof.nodes]
    assert kinds == [("roof", None), ("roof-segment", "gable")]
    assert roof.nodes[0]["position"] == [4.0, 3.0, 3.0]  # tâm đường bao, diềm ở đỉnh tường 3000 mm
    assert (roof.nodes[1]["width"], roof.nodes[1]["depth"], roof.nodes[1]["pitch"]) == (8.2, 6.2, 30.0)
    entry = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert entry["code"] == "BUILT"
    assert (entry["levelId"], entry["revision"], entry["heightMm"]) == (floor.row.level_id, document.revision, 3000)
    assert (entry["roofIds"], entry["userRemoved"], entry["hits"]) == ([roof.id], False, [])
    async with db_sessionmaker() as db:
        assert {row.changed_by for row in await log_rows(db, floor.row.pk)} == {SYSTEM_PIPELINE}
        building = (await db.execute(select(DrawingSetRow.building).where(DrawingSetRow.id == house.set_id))).scalar()
    assert frozen_proposal(building, house.set_id) is not None  # bản đóng băng còn nguyên cạnh `assembly`


async def test_assemble_drawing_sets__J06(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Chạy lại không đổi gì; bộ chưa xác nhận, đã xoá, không có bản đóng băng hay lượt chạy chưa xong → no-op."""
    house = await _house(db_sessionmaker, fake_clock)
    await assemble_sets(db_sessionmaker, fake_clock)
    before = await _document(db_sessionmaker, house.floors[0])
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    assert (await _document(db_sessionmaker, house.floors[0])).revision == before.revision

    idle = [
        await _house(db_sessionmaker, fake_clock, status="review"),
        await _house(db_sessionmaker, fake_clock, deleted_at=fake_clock.now()),
        await _house(db_sessionmaker, fake_clock, building=None),
        await _house(db_sessionmaker, fake_clock, building={"decisions": {}}),
        await _house(db_sessionmaker, fake_clock, _Plan(run_status="running")),
    ]
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    for other in idle:
        assert (await _document(db_sessionmaker, other.floors[0])).layer.roofs == ()
        assert await _assembly(db_sessionmaker, other) == {}


async def test_assemble_skips_floors_without_a_reviewed_roof_and_excluded_views(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Chỉ tầng có `RoofSpec` trong bản đóng băng mới vào lô; tầng không mang mái không bị đọc hay ghi."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan())
    lower, upper = house.floors
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        row.building = _frozen([_spec(upper.view_id, _Plan())])
        await db.commit()
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    assert (await _document(db_sessionmaker, lower)).layer.roofs == ()
    assert list(await _assembly(db_sessionmaker, house)) == [upper.view_id]


async def _remove_drawing(maker: Maker, floor: _Floor, clock: Clock) -> None:
    """Đánh dấu lượt tải của tầng đã gỡ (`removed_at`), như `DELETE …/drawing` để lại (NO-885)."""
    async with maker() as db:
        await db.execute(update(UploadRow).where(UploadRow.floor_pk == floor.row.pk).values(removed_at=clock.now()))
        await db.commit()


async def test_assemble_skips_a_floor_whose_drawing_was_removed(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """NO-885: tầng đã gỡ bản vẽ của hình không vào lô ráp — lớp vừa bị xoá sạch không nhận lại mái từ bộ."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan())
    removed, kept = house.floors
    await _remove_drawing(db_sessionmaker, removed, fake_clock)

    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    assert (await _document(db_sessionmaker, removed)).layer.roofs == ()
    assert list(await _assembly(db_sessionmaker, house)) == [kept.view_id]


async def test_lock_floor_refuses_a_view_whose_drawing_was_removed_after_planning(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Lượt gỡ commit giữa `_due` và khoá tầng: `lock_floor` đọc lại `removed_at` dưới khoá → `None` (bỏ qua)."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    due = assembly.Due(house.set_id, floor.view_id, floor.row.pk)
    async with db_sessionmaker() as db:
        assert await assembly.lock_floor(db, due) is not None
        await db.rollback()
    await _remove_drawing(db_sessionmaker, floor, fake_clock)

    async with db_sessionmaker() as db:
        assert await assembly.lock_floor(db, due) is None


async def test_assemble_rebuilds_an_untouched_roof_when_walls_or_height_change(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """M-16: tường đổi (lớp ghi lại) hay chiều cao tầng đổi → mái AI chưa sửa được dựng lại, cùng id, không thêm mái."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    first = (await _document(db_sessionmaker, floor)).layer.roofs[0]

    await _human_write(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (second,) = (await _document(db_sessionmaker, floor)).layer.roofs
    assert (second.id, second.nodes[1]["width"], second.edited) == (first.id, 9.7, False)

    async with db_sessionmaker() as db:
        row = (await db.execute(select(FloorRow).where(FloorRow.pk == floor.row.pk))).scalar_one()
        row.height_mm = 3300
        await db.commit()
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (third,) = (await _document(db_sessionmaker, floor)).layer.roofs
    assert third.nodes[0]["position"] == [4.75, 3.3, 3.0]
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()


async def test_assemble_never_overwrites_an_approved_roof(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """M-11 + M-16: mái máy dựng đã được người duyệt giữ nguyên khi tường đổi; kết quả chỉ ghi `ROOF_STALE`."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    built = (await _document(db_sessionmaker, floor)).layer.roofs[0]
    approved = built.model_copy(update={"source": "human", "reviewed": True})
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=(approved,))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})  # chỉ lưu bộ ba mới

    await _human_write(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"ROOF_STALE": 1})
    (kept,) = (await _document(db_sessionmaker, floor)).layer.roofs
    assert (kept.nodes, kept.source, kept.reviewed) == (built.nodes, "human", True)
    entry = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert (entry["code"], entry["roofIds"]) == ("ROOF_STALE", [built.id])


async def test_assemble_leaves_a_floor_with_a_hand_drawn_roof_alone(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """M-11: tầng đã có mái người vẽ → không thêm mái AI, kết quả `ROOF_KEPT`, tài liệu tầng không tăng `revision`."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    drawn = _hand_drawn(floor.row.level_id)
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=(drawn,))
    before = await _document(db_sessionmaker, floor)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"ROOF_KEPT": 1})
    after = await _document(db_sessionmaker, floor)
    assert (after.layer.roofs, after.revision) == (before.layer.roofs, before.revision)


async def test_assemble_never_recreates_a_roof_the_user_removed(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """M-11: người xoá mái AI → `userRemoved`, không tạo lại — kể cả khi pipeline chạy lại trước lượt quét kế tiếp."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=())
    async with db_sessionmaker() as db:  # pipeline chạy lại ngay sau khi người xoá
        runs = select(PipelineRunRow.upload_id).where(PipelineRunRow.floor_pk == floor.row.pk)
        upload_id = (await db.execute(runs)).scalars().first()
        assert upload_id is not None
        await _add_run(db, upload_id, floor.row.pk, _Plan())
        await db.commit()

    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    assert (await _document(db_sessionmaker, floor)).layer.roofs == ()
    entry = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert (entry["code"], entry["userRemoved"], entry["roofIds"]) == ("USER_REMOVED", True, [])

    await _human_write(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    assert (await _document(db_sessionmaker, floor)).layer.roofs == ()


async def _restore(maker: Maker, house: _House, floor: _Floor, clock: FakeClock, **changes: Any) -> None:
    """Phục hồi phiên bản (N19) như `versions._apply_restore`: ghi lớp của ảnh chụp, rồi bản "sau" mang
    `restored_from_id` chụp tài liệu thật."""
    await _human_write(maker, house, floor, clock, **changes)
    async with maker() as db:
        await record_version(
            db,
            floor_pk=floor.row.pk,
            actor_id=house.user.id,
            actor_name="Người phục hồi",
            note=None,
            clock=clock,
            restored_from_id="ver_TRUOC_KHI_CO_MAI",
            restore_base_revision=0,
        )
        await db.commit()


async def test_assemble_rebuilds_a_roof_a_version_restore_took_away(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """NO-601: phục hồi về ảnh chụp trước khi có mái làm mái vắng — không phải người xoá: dựng lại, không cờ dính.
    Cờ "người đã xoá" đã dính từ trước cũng được xoá khi phục hồi."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _restore(db_sessionmaker, house, floor, fake_clock, roofs=())
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    entry = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert (entry["code"], entry["userRemoved"], entry["roofIds"]) == ("BUILT", False, [roof_id(floor.row.pk)])

    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=())
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    await _restore(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    assert len((await _document(db_sessionmaker, floor)).layer.roofs) == 1


async def test_assemble_keeps_a_user_removal_made_after_a_restore(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """NO-601: phục hồi về ảnh chụp **có** mái, rồi người xoá mái trước lượt ráp kế tiếp → vẫn `USER_REMOVED`."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _restore(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=())
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    assert (await _document(db_sessionmaker, floor)).layer.roofs == ()


async def test_assemble_one_bad_floor_does_not_block_the_others(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """M-15: lượt mang `OPEN_ENVELOPE` → `ROOF_SHAPE_COMPLEX`; lượt chạy hỏng trên tầng còn lớp tốt vẫn có mái; tầng có
    kết quả lưu hỏng chỉ bị đếm `FAILED` kèm log; tầng lành cuối danh sách vẫn có mái."""
    house = await _house(
        db_sessionmaker,
        fake_clock,
        _Plan(run_status="failed"),
        _Plan(checks=("ROOMS_WITHOUT_DOOR", "OPEN_ENVELOPE")),
        _Plan(),
        _Plan(),
    )
    failed, leaky, broken, good = house.floors
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        row.building = row.building | {"assembly": {broken.view_id: {"code": "KHONG-CO-MA-NAY"}}}
        await db.commit()

    done = await assemble_sets(db_sessionmaker, fake_clock)
    assert done == Counter({"BUILT": 2, "ROOF_SHAPE_COMPLEX": 1, "FAILED": 1})
    assert "drawing_set_assemble_floor_failed" in caplog.text
    roofs = [len((await _document(db_sessionmaker, floor)).layer.roofs) for floor in house.floors]
    assert roofs == [1, 0, 0, 1]
    stored = await _assembly(db_sessionmaker, house)
    assert (stored[failed.view_id]["code"], stored[leaky.view_id]["code"]) == ("BUILT", "ROOF_SHAPE_COMPLEX")
    assert stored[good.view_id]["code"] == "BUILT"
    # NO-599: tầng lỗi mang mục đánh dấu hỏng với bộ ba lúc chọn (mục cũ hỏng dạng: không lịch sử nào để giữ)
    marker = stored[broken.view_id]
    assert (marker["code"], marker["revision"], marker["heightMm"]) == ("FAILED", 1, broken.row.height_mm)
    assert (marker["fingerprint"], marker["roofIds"], marker["userRemoved"]) == (None, [], False)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    await _set_height(db_sessionmaker, broken, 3300)  # bộ ba đổi → thử lại, mục đánh dấu hỏng đọc được như lượt trước
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})


async def _set_height(maker: Maker, floor: _Floor, height_mm: int) -> None:
    """Đổi chiều cao tầng (một phần của bộ ba dấu vân)."""
    async with maker() as db:
        row = (await db.execute(select(FloorRow).where(FloorRow.pk == floor.row.pk))).scalar_one()
        row.height_mm = height_mm
        await db.commit()


async def test_assemble_marks_an_unknown_error_and_keeps_the_user_removed_flag(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """NO-599: lỗi lạ (`TypeError`) khi dựng mái → mục đánh dấu hỏng giữ cờ "người đã xoá" của lượt trước, rồi lỗi nổi
    lên (R-16); lượt sau không thử lại tầng đó; bộ ba đổi thì ráp lại và mái người đã xoá vẫn không quay lại (M-11)."""

    def broken(*_: object, **__: object) -> None:
        """Dựng mái giả ném lỗi lạ."""
        raise TypeError("hỏng")

    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=())
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    before = (await _assembly(db_sessionmaker, house))[floor.view_id]

    monkeypatch.setattr(assembly, "build_roof", broken)
    await _set_height(db_sessionmaker, floor, 3300)
    with pytest.raises(TypeError):
        await assemble_sets(db_sessionmaker, fake_clock)
    assert "drawing_set_assemble_floor_failed" in caplog.text
    marker = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert marker == before | {"code": "FAILED", "heightMm": 3300}
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()

    monkeypatch.undo()
    await _set_height(db_sessionmaker, floor, 3600)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    assert (await _document(db_sessionmaker, floor)).layer.roofs == ()


async def test_assemble_sees_a_restore_made_before_a_failed_sweep(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NO-805: người xoá mái → phục hồi về ảnh chụp không mái → lượt ráp kế tiếp hỏng: mục hỏng đã tính lần phục hồi
    (không còn cờ "người đã xoá"), nên khi bộ ba đổi mái được dựng lại thay vì `USER_REMOVED`."""

    def broken(*_: object, **__: object) -> None:
        """Dựng mái giả ném lỗi lạ."""
        raise TypeError("hỏng")

    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _human_write(db_sessionmaker, house, floor, fake_clock, roofs=())
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    await _restore(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))

    monkeypatch.setattr(assembly, "build_roof", broken)
    with pytest.raises(TypeError):
        await assemble_sets(db_sessionmaker, fake_clock)
    marker = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert (marker["code"], marker["userRemoved"], marker["roofIds"]) == ("FAILED", False, [])

    monkeypatch.undo()
    await _set_height(db_sessionmaker, floor, 3300)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})


async def test_assemble_defers_a_floor_locked_elsewhere_and_goes_on(
    db_url: str, db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """NO-599: hết `lock_timeout` (dòng bộ đang bị khoá nơi khác, Postgres thật) → `DEFERRED`, không lưu gì, tầng của
    bộ sau vẫn được ráp; khoá nhả thì lượt sau ráp nốt."""
    first, second = await _house(db_sessionmaker, fake_clock), await _house(db_sessionmaker, fake_clock)
    locked = min(first, second, key=lambda house: house.set_id)  # bộ đầu tiên trong thứ tự của lô
    other = second if locked is first else first
    settings = DatabaseSettings(
        database_url=db_url, db_lock_timeout_ms=200, db_connect_timeout_s=int(GATE_CONNECT_TIMEOUT_S)
    )
    engine = create_engine(settings)
    try:
        async with db_sessionmaker() as holder:
            await holder.execute(select(DrawingSetRow).where(DrawingSetRow.id == locked.set_id).with_for_update())
            done = await assemble_sets(create_sessionmaker(engine), fake_clock)
            await holder.rollback()
    finally:
        await engine.dispose()
    assert done == Counter({"DEFERRED": 1, "BUILT": 1})
    assert "drawing_set_assemble_floor_deferred" in caplog.text
    assert (await _assembly(db_sessionmaker, locked), len(await _assembly(db_sessionmaker, other))) == ({}, 1)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})


async def test_assemble_marks_a_code_level_sql_error_like_any_other(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lỗi SQL không phải hạ tầng (vi phạm ràng buộc, lỗi của mã) → mục đánh dấu hỏng rồi nổi lên, không `DEFERRED`."""
    house = await _house(db_sessionmaker, fake_clock)

    async def violate(*_: object) -> str:
        """Lượt ráp giả vấp ràng buộc."""
        raise IntegrityError("UPDATE", {}, Exception("vi phạm"))

    monkeypatch.setattr(assembly, "_assemble_floor", violate)
    with pytest.raises(IntegrityError):
        await assemble_sets(db_sessionmaker, fake_clock)
    assert (await _assembly(db_sessionmaker, house))[house.floors[0].view_id]["code"] == "FAILED"


async def test_assemble_finishes_the_batch_then_raises_the_first_unknown_error(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review PR 147 finding 1: hai tầng lỗi lạ khác nhau → cả hai mang mục `FAILED`, tầng lành sau chúng vẫn có mái,
    và lỗi **đầu tiên** nổi lên sau khi cả lô đã chạy; lượt sau không còn việc."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan(), _Plan())
    first, second, good = house.floors
    errors: dict[str, Exception] = {first.row.level_id: TypeError("đầu"), second.row.level_id: KeyError("sau")}
    real = assembly.build_roof

    def flaky(layer: SpatialLayer, spec: RoofSpec, level: LevelSpec | None, **kwargs: Any) -> Any:
        """Dựng mái thật, trừ hai tầng đầu ném lỗi lạ."""
        if kwargs["level_id"] in errors:
            raise errors[kwargs["level_id"]]
        return real(layer, spec, level, **kwargs)

    monkeypatch.setattr(assembly, "build_roof", flaky)
    with pytest.raises(TypeError, match="đầu"):
        await assemble_sets(db_sessionmaker, fake_clock)
    stored = await _assembly(db_sessionmaker, house)
    assert [stored[floor.view_id]["code"] for floor in house.floors] == ["FAILED", "FAILED", "BUILT"]
    assert len((await _document(db_sessionmaker, good)).layer.roofs) == 1
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()


@pytest.mark.parametrize(
    ("error", "deferred"),
    [(PoolTimeoutError("QueuePool limit reached"), True), (ConnectionResetError("kho ngoài DB"), False)],
)
async def test_assemble_defers_only_database_infrastructure_errors(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch, error: Exception, deferred: bool
) -> None:
    """Review PR 147 finding 2: hết pool kết nối (`sqlalchemy.exc.TimeoutError`, không phải `DBAPIError`) → `DEFERRED`,
    không lưu gì; lỗi kết nối **ngoài** DB (`OSError`) là lỗi lạ: mục `FAILED` rồi nổi lên."""
    house = await _house(db_sessionmaker, fake_clock)

    async def failing(*_: object) -> str:
        """Lượt ráp giả ném `error`."""
        raise error

    monkeypatch.setattr(assembly, "_assemble_floor", failing)
    if deferred:
        assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"DEFERRED": 1})
        assert await _assembly(db_sessionmaker, house) == {}
    else:
        with pytest.raises(ConnectionResetError):
            await assemble_sets(db_sessionmaker, fake_clock)
        assert (await _assembly(db_sessionmaker, house))[house.floors[0].view_id]["code"] == "FAILED"


async def test_mark_failed_keeps_a_result_another_sweep_just_stored(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Review PR 147 finding 3: mục đang lưu đã mang đúng bộ ba của tầng hỏng với mã khác `FAILED` (lượt quét chồng
    vừa ráp xong) → giữ nguyên; bộ ba khác, hay mục đang lưu cũng là `FAILED`, thì ghi mục đánh dấu hỏng như cũ."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    entry = (await _assembly(db_sessionmaker, house))[floor.view_id]
    item = assembly._Planned(
        house.set_id,
        floor.view_id,
        floor.row.pk,
        floor.row.level_id,
        entry["runId"],
        entry["revision"],
        entry["heightMm"],
    )
    await assembly._mark_failed(db_sessionmaker, item)
    assert (await _assembly(db_sessionmaker, house))[floor.view_id] == entry
    later = replace(item, revision=item.revision + 1)
    await assembly._mark_failed(db_sessionmaker, later)
    marker = (await _assembly(db_sessionmaker, house))[floor.view_id]
    assert marker == entry | {"code": "FAILED", "revision": later.revision, "hits": []}
    await assembly._mark_failed(db_sessionmaker, later)
    assert (await _assembly(db_sessionmaker, house))[floor.view_id] == marker


async def test_assemble_marks_nothing_on_a_set_that_left_confirmed(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bộ bị mở lại giữa lượt ráp hỏng và lúc lưu mục đánh dấu hỏng → không lưu gì (bộ không còn được ráp)."""
    house = await _house(db_sessionmaker, fake_clock)

    async def reopen_then_fail(*_: object) -> str:
        """Lượt ráp giả: người dùng mở lại bộ (giao dịch riêng, đã commit) rồi lượt ráp ném lỗi."""
        async with db_sessionmaker() as db:
            row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
            row.status = "review"
            await db.commit()
        raise ValueError("hỏng")

    monkeypatch.setattr(assembly, "_assemble_floor", reopen_then_fail)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"FAILED": 1})
    assert await _assembly(db_sessionmaker, house) == {}


async def test_assemble_keeps_the_roof_when_a_rerun_fails(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Lượt chạy lại bị huỷ hay hỏng không ghi lớp: mái đang khớp tường giữ nguyên, tài liệu tầng không tăng `revision`;
    tầng chưa từng có tường thì `NO_WALLS`."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan(run_status="failed"))
    roofed, bare = house.floors
    await _human_write(db_sessionmaker, house, bare, fake_clock, walls=(), rooms=())  # lượt đầu hỏng: tầng trống
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1, "NO_WALLS": 1})
    before = await _document(db_sessionmaker, roofed)
    async with db_sessionmaker() as db:
        runs = select(PipelineRunRow.upload_id).where(PipelineRunRow.floor_pk == roofed.row.pk)
        upload_id = (await db.execute(runs)).scalars().one()
        await _add_run(db, upload_id, roofed.row.pk, _Plan(run_status="failed"))
        await db.commit()

    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    after = await _document(db_sessionmaker, roofed)
    assert (after.layer.roofs, after.revision) == (before.layer.roofs, before.revision)
    assert (await _document(db_sessionmaker, bare)).layer.roofs == ()


async def test_assemble_ignores_a_frozen_snapshot_of_another_version(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Bản đóng băng khác `FROZEN_VERSION` không vào lô: không khoá, không ghi, không lặp lại mỗi phút."""
    house = await _house(db_sessionmaker, fake_clock)
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        row.building = {"confirmed": row.building["confirmed"] | {"schemaVersion": 2}}
        await db.commit()
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    assert await _assembly(db_sessionmaker, house) == {}


async def test_assemble_respects_the_batch_limit(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Lô có trần: phần còn lại sang lượt quét sau, không tầng nào bị bỏ đói."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan(), _Plan())
    assert await assemble_sets(db_sessionmaker, fake_clock, batch=2) == Counter({"BUILT": 2})
    assert await assemble_sets(db_sessionmaker, fake_clock, batch=2) == Counter({"BUILT": 1})
    assert len(await _assembly(db_sessionmaker, house)) == 3


async def _newer_set(maker: Maker, house: _House, *floors: _Floor, roofs: bool | None) -> tuple[str, list[str]]:
    """Bộ `confirmed` mới hơn `house` nhắm lại các tầng `floors` (mỗi tầng một hình); trả id bộ và id các hình.

    `roofs`: `True` — bản đóng băng mang mái `hip` cho mọi hình; `False` — bản đóng băng đọc được mà không mái nào
    (người duyệt bỏ mái, NO-602); `None` — không có `building` (xác nhận của FE cũ).
    """
    async with maker() as db:
        newer = await make_drawing_set(db, project=house.project, status="confirmed")
        file = await make_set_file(db, drawing_set=newer, status="complete")
        views: list[str] = []
        for ord_, floor in enumerate(floors):
            upload = await make_upload(db, project=house.project, floor=floor.row, status="complete")
            view = await make_set_view(
                db,
                file=file,
                ord=ord_,
                kind="plan",
                kind_confidence=1.0,
                target_mode="floor",
                target_floor_pk=floor.row.pk,
                upload_id=upload.id,
            )
            views.append(view.id)
        if roofs is not None:
            newer.building = _frozen([_spec(view_id, _Plan(form="hip")) for view_id in views] if roofs else [])
        await db.commit()
        assert newer.id > house.set_id
        return newer.id, views


async def test_assemble_only_the_newest_confirmed_set_roofs_a_shared_floor(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Bộ mới nhắm tầng của bộ cũ với dạng mái khác: chỉ bộ mới ráp, thay mái AI chưa sửa của bộ cũ tại chỗ; hai bộ
    không thay mái của nhau mãi (lượt quét kế tiếp không còn việc)."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    newer_id, (view_id,) = await _newer_set(db_sessionmaker, house, floor, roofs=True)

    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (roof,) = (await _document(db_sessionmaker, floor)).layer.roofs
    assert (roof.id, roof.nodes[1]["roofType"]) == (roof_id(floor.row.pk), "hip")
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    stored = await _assembly(db_sessionmaker, _House(newer_id, house.project, house.user, ()))
    assert stored[view_id]["code"] == "BUILT"


async def test_assemble_a_newer_set_without_a_roof_does_not_take_the_floor(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Merge-review PR 121: bộ mới hơn cũng nhắm tầng nhưng không mang mái cho tầng đó (xác nhận không có `building`)
    không che bộ cũ: tường đổi thì mái AI của bộ cũ vẫn được dựng lại theo tường, không nằm lại mãi."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    await _newer_set(db_sessionmaker, house, floor, roofs=None)

    await _human_write(db_sessionmaker, house, floor, fake_clock, rooms=(_room(floor.row.level_id, WIDER),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (roof,) = (await _document(db_sessionmaker, floor)).layer.roofs
    assert roof.nodes[1]["width"] == 9.7
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()


async def test_assemble_a_newer_set_that_drops_the_roof_retires_the_old_ai_roof(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """NO-602: bộ mới hơn nhắm hai tầng mà bản đóng băng không mang mái → bộ cũ gỡ mái AI chưa sửa, mái đã duyệt giữ
    nguyên (M-11), cả hai lưu `OUT_OF_SCOPE`; lượt sau im; bộ mới bị xoá thì mái AI được dựng lại."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(), _Plan())
    untouched, approved = house.floors
    await assemble_sets(db_sessionmaker, fake_clock)
    (roof,) = (await _document(db_sessionmaker, approved)).layer.roofs
    kept = roof.model_copy(update={"source": "human", "reviewed": True})
    await _human_write(db_sessionmaker, house, approved, fake_clock, roofs=(kept,))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})  # chỉ lưu bộ ba mới
    newer_id, _ = await _newer_set(db_sessionmaker, house, untouched, approved, roofs=False)

    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"OUT_OF_SCOPE": 2})
    assert (await _document(db_sessionmaker, untouched)).layer.roofs == ()
    assert (await _document(db_sessionmaker, approved)).layer.roofs == (kept,)
    entry = (await _assembly(db_sessionmaker, house))[untouched.view_id]
    assert (entry["code"], entry["roofIds"], entry["userRemoved"]) == ("OUT_OF_SCOPE", [], False)
    held = (await _assembly(db_sessionmaker, house))[approved.view_id]  # mái đã duyệt: lịch sử M-11 vẫn giữ
    assert (held["code"], held["roofIds"]) == ("OUT_OF_SCOPE", [roof.id])
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()

    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == newer_id))).scalar_one()
        row.deleted_at = fake_clock.now()
        await db.commit()
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 2})
    assert len((await _document(db_sessionmaker, untouched)).layer.roofs) == 1


async def test_assemble_two_sweeps_at_once_write_one_roof(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Hai lượt quét chồng nhau (beat gửi lặp): lượt sau chờ khoá dòng bộ rồi thấy mái đã có — một mái, một lần ghi.

    NO-807: `_due` chọn việc ngoài khoá, nên khi máy tải nặng lượt sau có thể chọn việc sau khi lượt đầu đã commit
    (không còn việc), hay hết `lock_timeout` khi chờ (`DEFERRED`). Cả hai thứ tự đều đúng; bất biến là một mái, một lần
    ghi."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    first, second = await asyncio.gather(
        assemble_sets(db_sessionmaker, fake_clock), assemble_sets(db_sessionmaker, fake_clock)
    )
    built, other = sorted((first, second), key=lambda done: done != Counter({"BUILT": 1}))
    assert built == Counter({"BUILT": 1})
    assert other in (Counter({"BUILT": 1}), Counter(), Counter({"DEFERRED": 1}))
    document = await _document(db_sessionmaker, floor)
    assert (len(document.layer.roofs), document.revision) == (1, 2)


async def test_assemble_waits_for_a_concurrent_human_write_and_keeps_their_roof(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Ghi đồng thời với người dùng: lượt quét chờ khoá tài liệu tầng, rồi thấy mái người vừa vẽ và không ghi đè."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    document = await _document(db_sessionmaker, floor)
    drawn = _hand_drawn(floor.row.level_id)
    async with db_sessionmaker() as human:
        layer = document.layer.model_copy(update={"roofs": (drawn,)})
        await write(
            human, floor=floor.row, actor=house.user, clock=fake_clock, base_revision=document.revision, layer=layer
        )
        sweep = asyncio.create_task(assemble_sets(db_sessionmaker, fake_clock))
        await asyncio.sleep(0.2)
        assert not sweep.done()  # đang chờ khoá dòng tài liệu mà giao dịch của người giữ
        await human.commit()
    assert await sweep == Counter({"ROOF_KEPT": 1})
    assert (await _document(db_sessionmaker, floor)).layer.roofs == (drawn,)


async def test_a_stale_human_save_after_assembly_gets_the_usual_conflict(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Người dùng lưu bằng bản cũ sau khi mái được ráp: 409 kèm thay đổi của máy (W20), mái AI không bị mất lặng lẽ."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    stale = await _document(db_sessionmaker, floor)
    await assemble_sets(db_sessionmaker, fake_clock)
    async with db_sessionmaker() as db:
        with pytest.raises(VersionConflictError) as caught:
            await write(
                db, floor=floor.row, actor=house.user, clock=fake_clock, base_revision=stale.revision, layer=stale.layer
            )
    assert {change.entity_type for change in caught.value.remote_changes} == {"roof"}


async def test_assemble_floor_skips_work_that_vanished_after_selection(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """J06: giữa lúc chọn việc và lúc khoá, hình không còn mái, tầng mất, lượt chạy mới chưa xong hay bộ bị mở lại →
    `SKIPPED`, không ghi gì."""
    house = await _house(db_sessionmaker, fake_clock)
    running = await _house(db_sessionmaker, fake_clock, _Plan(run_status="running"))
    (floor,) = house.floors
    due = assembly.Due(house.set_id, floor.view_id, floor.row.pk)
    vanished = [
        replace(due, view_id="dsv_khong_co_mai"),
        replace(due, floor_pk=-1),
        assembly.Due(running.set_id, running.floors[0].view_id, running.floors[0].row.pk),
    ]
    async with db_sessionmaker() as db:
        for item in vanished:
            assert await assembly._assemble_floor(db, item, fake_clock) == "SKIPPED"
        await db.rollback()
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        row.status = "review"
        await db.commit()
        assert await assembly._assemble_floor(db, due, fake_clock) == "SKIPPED"
    assert (await _document(db_sessionmaker, floor)).layer.roofs == ()
    assert await _assembly(db_sessionmaker, house) == {}


# ---------------------------------------------------------------- build_roof (không DB)
def _built(
    layer: SpatialLayer, plan: _Plan, *, leaky: bool = False, below: SpatialLayer | None = None
) -> tuple[Roof | str, tuple[Any, ...]]:
    """`build_roof` cho tầng `L-0000000001` cao 3000 với `RoofSpec` của `plan`."""
    level = LevelSpec(level_ref="V1", elevation_mm=_measured(0), height_mm=_measured(3000))
    return build_roof(
        layer,
        _spec("V1", plan),
        level,
        own_id=roof_id(1),
        level_id="L-0000000001",
        height_mm=3000,
        leaky=leaky,
        below=below,
    )


WIDE = ((-900, -900), (8900, -900), (8900, 6900), (-900, 6900))  # tầng dưới thò 900 mm quanh `RECT`
MANSARD = _Plan(form="mansard", roof={"pitch_deg": _measured(70.0)})


@pytest.mark.parametrize(
    ("below", "size", "ratio", "eave"),
    [
        (_layer(LEVEL, _room(LEVEL, WIDE)), (10.0, 8.0), 0.1125, 0.52727),  # 3000 - 900 x tan 70°
        (_layer(LEVEL, _room(LEVEL, RECT)), (8.2, 6.2), 0.15, 3.0),  # cùng đường bao: không có dải
        (_layer(LEVEL), (8.2, 6.2), 0.15, 3.0),  # tầng dưới không phòng
        (SpatialLayer(walls=(), openings=(), rooms=(), furniture=()), (8.2, 6.2), 0.15, 3.0),  # không tường
        (None, (8.2, 6.2), 0.15, 3.0),
    ],
    ids=["dai-900", "khong-dai", "duoi-khong-phong", "duoi-khong-tuong", "khong-tang-duoi"],
)
def test_build_roof_seats_a_mansard_on_the_storey_below(
    below: SpatialLayer | None, size: tuple[float, float], ratio: float, eave: float
) -> None:
    """Mansard (NO-995): chân mái ở mép tầng dưới, sườn 70° gãy đúng đỉnh tường áp mái nên diềm hạ xuống; không đo
    được dải thì mái ngồi trên đỉnh tường với tỉ lệ sườn mặc định của Pascal."""
    roof, _ = _built(_layer(LEVEL, _room(LEVEL, RECT)), MANSARD, below=below)
    assert isinstance(roof, Roof)
    segment = roof.nodes[1]
    assert (segment["roofType"], (segment["width"], segment["depth"])) == ("mansard", size)
    assert segment["mansardSteepWidthRatio"] == ratio
    position = roof.nodes[0]["position"]
    assert isinstance(position, list)
    assert position[1] == pytest.approx(eave, abs=1e-5)
    gable, _ = _built(_layer(LEVEL, _room(LEVEL, RECT)), _Plan(), below=below)
    assert isinstance(gable, Roof)
    assert (gable.nodes[1]["width"], gable.nodes[1]["depth"]) == (8.2, 6.2)  # dạng khác không nới theo tầng dưới


def test_build_roof_spreads_a_mansard_over_an_l_shape_with_one_run() -> None:
    """Mansard chữ L (NO-999): hai mặt, chung quãng sườn 15 % cạnh ngắn nhỏ nhất (không có tầng dưới); dốc phần trên
    đọc được hạ tỉ lệ chiều cao của sườn dưới 0,9."""
    plan = _Plan(form="mansard", roof={"pitch_deg": _measured(70.0), "upper_pitch_deg": _measured(30.0)})
    roof, _ = _built(_layer(LEVEL, _room(LEVEL, L_SHAPE)), plan)
    assert isinstance(roof, Roof)
    faces = [
        {key: face[key] for key in ("width", "depth", "mansardSteepWidthRatio", "mansardSteepHeightRatio")}
        for face in roof.nodes[1:]
    ]
    numbers = [{key: float(value) for key, value in face.items() if isinstance(value, float | int)} for face in faces]
    runs = [face["mansardSteepWidthRatio"] * min(face["width"], face["depth"]) for face in numbers]
    assert len(runs) == 2
    assert runs[0] == pytest.approx(runs[1], abs=1e-4)
    assert all(face["mansardSteepHeightRatio"] < 0.9 for face in numbers)


def test_build_roof_covers_an_l_shape_with_two_gable_faces() -> None:
    """Đường bao chữ L: hai mặt mái hai dốc trong một mái; phòng loggia không tính vào đường bao."""
    loggia = _room(LEVEL, ((8000, 0), (12000, 0), (12000, 3000), (8000, 3000)), usage="loggia", suffix="2")
    roof, hits = _built(_layer(LEVEL, _room(LEVEL, L_SHAPE), loggia), _Plan())
    assert isinstance(roof, Roof)
    assert [node["type"] for node in roof.nodes] == ["roof", "roof-segment", "roof-segment"]
    assert hits == ()


@pytest.mark.parametrize(("form", "faces"), [("gable", 1), ("hip", 1), ("flat", 3)])
def test_build_roof_covers_a_recessed_loggia_only_when_pitched(form: str, faces: int) -> None:
    """Lô gia lõm giữa hai cánh nhà (NO-994): mái dốc phủ qua nên đường bao là một chữ nhật, một mặt mái; mái bằng giữ
    luật cũ (lô gia không có mái) nên đường bao chữ U ra ba mặt."""
    rooms = [
        _room(LEVEL, ((0, 0), (3000, 0), (3000, 6000), (0, 6000))),
        _room(LEVEL, ((5000, 0), (8000, 0), (8000, 6000), (5000, 6000)), suffix="2"),
        _room(LEVEL, ((3000, 3000), (5000, 3000), (5000, 6000), (3000, 6000)), suffix="3"),
        _room(LEVEL, ((3000, 0), (5000, 0), (5000, 3000), (3000, 3000)), usage="loggia", suffix="4"),
    ]
    roof, _ = _built(_layer(LEVEL, *rooms), _Plan(form=form))
    assert isinstance(roof, Roof)
    assert sum(node["type"] == "roof-segment" for node in roof.nodes) == faces


@pytest.mark.parametrize(
    ("name", "width_m"),
    [
        ("Sân thượng", 8.2),
        ("BAN CÔNG 2", 8.2),
        ("Roof terrace", 8.2),
        ("Balcony", 8.2),
        ("Patio", 8.2),
        ("Phòng ngủ", 12.2),
        ("Sân", 12.2),  # thiết kế chỉ nêu năm tên trên; "sân" một mình còn là sân trong có mái
    ],
)
def test_build_roof_leaves_terraces_and_balconies_unroofed(name: str, width_m: float) -> None:
    """Thiết kế §2.C Câu 5 bước 1: phòng tên sân thượng/ban công không có mái che dù `usage` không phải loggia."""
    beside = _room(LEVEL, ((8000, 0), (12000, 0), (12000, 6000), (8000, 6000)), name=name, suffix="2")
    roof, _ = _built(_layer(LEVEL, _room(LEVEL, RECT), beside), _Plan())
    assert isinstance(roof, Roof)
    assert roof.nodes[1]["width"] == width_m


@pytest.mark.parametrize(
    ("layer", "plan", "expected"),
    [
        (SpatialLayer(walls=(), openings=(), rooms=(_room(LEVEL, RECT),), furniture=()), _Plan(), "NO_WALLS"),
        (_layer(LEVEL), _Plan(), "NO_WALLS"),
        (_layer(LEVEL, _room(LEVEL, RECT, usage="loggia")), _Plan(), "NO_WALLS"),
        (_layer(LEVEL, _room(LEVEL, L_SHAPE)), _Plan(form="shed"), "ROOF_SHAPE_COMPLEX"),
        (
            _layer(LEVEL, _room(LEVEL, RECT), _room(LEVEL, ((20000, 0), (24000, 0), (24000, 4000)), suffix="2")),
            _Plan(),
            "ROOF_SHAPE_COMPLEX",
        ),
        (_layer(LEVEL, _room(LEVEL, ((0, 0), (9000, 0), (0, 7000)))), _Plan(), "ROOF_SHAPE_COMPLEX"),
        (_layer(LEVEL, _room(LEVEL, RECT)), _Plan(form="dutch"), "ROOF_SHAPE_COMPLEX"),
        (_layer(LEVEL, _room(LEVEL, RECT)), _Plan(roof={"pitch_deg": _measured(89.0)}), "ROOF_SHAPE_COMPLEX"),
        (_layer(LEVEL, _room(LEVEL, RECT)), _Plan(roof={"pitch_deg": _measured("dốc")}), "ROOF_SHAPE_COMPLEX"),
    ],
    ids=[
        "khong-tuong",
        "khong-phong",
        "chi-loggia",
        "mot-doc-chu-L",
        "phong-roi",
        "tam-giac",
        "dang-la",
        "doc-qua-tran",
        "doc-khong-phai-so",
    ],
)
def test_build_roof_refuses_floors_it_cannot_roof(layer: SpatialLayer, plan: _Plan, expected: str) -> None:
    """M-01/M-15: không tường, không phòng có mái che → `NO_WALLS`; hình hay thông số không dựng nổi → vẽ tay."""
    assert _built(layer, plan) == (expected, ())


def test_build_roof_on_a_leaky_floor_needs_walls_under_the_outline() -> None:
    """M-15: lượt báo tường hở vẫn có mái khi đường bao nằm trên tường; phòng không có tường quanh thì vẽ tay."""
    points = [Point(x=x, y=y) for x, y in RECT]
    walls = tuple(
        make_wall(LEVEL, entity_id=f"W-TESTWALL0{i}").model_copy(update={"centreline": Segment(start=start, end=end)})
        for i, (start, end) in enumerate(zip(points, [*points[1:], points[0]], strict=True))
    )
    walled = SpatialLayer(walls=walls, openings=(), rooms=(_room(LEVEL, RECT),), furniture=())
    assert isinstance(_built(walled, _Plan(), leaky=True)[0], Roof)
    assert _built(_layer(LEVEL, _room(LEVEL, RECT)), _Plan(), leaky=True) == ("ROOF_SHAPE_COMPLEX", ())


def test_build_roof_puts_a_flat_roof_on_an_l_shaped_floor() -> None:
    """NO-624 (thiết kế §2.C Câu 2): mái bằng chữ L là mỗi chữ nhật một tấm `flat`; một dốc chữ L vẫn vẽ tay."""
    roof, _ = _built(_layer(LEVEL, _room(LEVEL, L_SHAPE)), _Plan(form="flat"))
    assert isinstance(roof, Roof)
    assert [node["roofType"] for node in roof.nodes[1:]] == ["flat", "flat"]


def test_build_roof_uses_the_envelope_wall_thickness_and_a_flat_roof_has_no_overhang() -> None:
    """Đường bao nới nửa bề dày tường **bao** (300 → 150 mm mỗi phía), không phải tường ngăn; mái bằng không đua."""
    thick = make_wall(LEVEL, entity_id="W-TESTWALL02", thickness=300).model_copy(update={"kind": "envelope"})
    layer = SpatialLayer(walls=(make_wall(LEVEL), thick), openings=(), rooms=(_room(LEVEL, RECT),), furniture=())
    roof, _ = _built(layer, _Plan(form="flat"))
    assert isinstance(roof, Roof)
    segment = roof.nodes[1]
    assert (segment["roofType"], segment["width"], segment["depth"]) == ("flat", 8.3, 6.3)
    assert (segment["overhang"], segment["wallThickness"]) == (0.0, 0.3)


@pytest.mark.parametrize(
    ("ridge_mm", "hits"),
    [
        (4790, 0),  # tính được: 3000 + 3100·tan30° = 4790
        (5090, 0),  # lệch đúng 300 mm: còn trong dung sai
        (5200, 1),
    ],
)
def test_m04_records_a_ridge_that_disagrees_with_the_pitch(ridge_mm: int, hits: int) -> None:
    """M-04: cốt đỉnh người duyệt nhập lệch quá 300 mm so với đỉnh tính từ độ dốc → vẫn dựng, ghi vi phạm kèm hai số."""
    plan = _Plan(roof={"ridge_elevation_mm": _measured(ridge_mm, "reviewer")})
    roof, found = _built(_layer(LEVEL, _room(LEVEL, RECT)), plan)
    assert isinstance(roof, Roof)
    assert len(found) == hits
    if found:
        assert (found[0].code, found[0].level, found[0].values) == ("M-04", "warning", (5200, 4790))


def test_m04_is_silent_without_a_ridge_or_on_a_flat_roof() -> None:
    """Không có cốt đỉnh, không có cốt diềm, mái bằng, hoặc cốt đỉnh không phải số: không có gì để so."""
    layer = _layer(LEVEL, _room(LEVEL, RECT))
    ridge = {"ridge_elevation_mm": _measured(9000, "reviewer")}
    assert _built(layer, _Plan())[1] == ()
    assert _built(layer, _Plan(roof=ridge | {"eave_elevation_mm": None}))[1] == ()
    assert _built(layer, _Plan(form="flat", roof=ridge))[1] == ()
    unread, found = _built(layer, _Plan(roof={"ridge_elevation_mm": _measured("cao", "reviewer")}))
    assert isinstance(unread, Roof)  # cốt không phải số chỉ mất phép so, mái vẫn dựng
    assert found == ()


async def test_assemble_measures_the_mansard_band_on_the_storey_below(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Mái Mansard của tầng trên cùng đo dải trên tài liệu của tầng có cốt thấp hơn gần nhất (NO-995); tầng dưới không
    mang mái thì không được ráp. Bộ chỉ một tầng: không có tầng dưới, mái ngồi trên đỉnh tường."""
    house = await _house(db_sessionmaker, fake_clock, _Plan(outline=WIDE), MANSARD)
    lower, attic = house.floors
    building = _frozen([_spec(attic.view_id, MANSARD)])
    building["confirmed"]["proposal"]["levels"] = [
        LevelSpec(level_ref=floor.view_id, elevation_mm=_measured(mm), height_mm=_measured(3000)).model_dump(
            mode="json", by_alias=True
        )
        for floor, mm in ((lower, 0), (attic, 3000))
    ]
    async with db_sessionmaker() as db:
        await db.execute(update(DrawingSetRow).where(DrawingSetRow.id == house.set_id).values(building=building))
        await db.commit()
    alone = await _house(db_sessionmaker, fake_clock, MANSARD)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 2})

    (roof,) = (await _document(db_sessionmaker, attic)).layer.roofs
    assert (roof.nodes[1]["width"], roof.nodes[1]["depth"], roof.nodes[1]["mansardSteepWidthRatio"]) == (
        10.0,
        8.0,
        0.1125,
    )
    assert not (await _document(db_sessionmaker, lower)).layer.roofs
    (seated,) = (await _document(db_sessionmaker, alone.floors[0])).layer.roofs
    assert (seated.nodes[1]["mansardSteepWidthRatio"], seated.nodes[0]["position"]) == (0.15, [4.0, 3.0, 3.0])
    entry = (await _assembly(db_sessionmaker, house))[attic.view_id]
    revision = (await _document(db_sessionmaker, lower)).revision
    assert (entry["belowFloorPk"], entry["belowRevision"]) == (lower.row.pk, revision)
    assert (await _assembly(db_sessionmaker, alone))[alone.floors[0].view_id]["belowFloorPk"] is None

    # NO-999: người sửa tầng dưới (dải hẹp lại 600 mm) → mái Mansard ráp lại; không đổi gì thì không ráp nữa.
    narrow = ((-600, -600), (8600, -600), (8600, 6600), (-600, 6600))
    await _human_write(db_sessionmaker, house, lower, fake_clock, rooms=(_room(lower.row.level_id, narrow),))
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (moved,) = (await _document(db_sessionmaker, attic)).layer.roofs
    assert (moved.nodes[1]["width"], moved.nodes[1]["depth"]) == (9.4, 7.4)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()


async def test_m04_hit_is_stored_with_the_assembly_result(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Vi phạm lúc ráp ra `building.assembly[…].hits` dạng `RuleHit` (mã, mức, hình, số liệu)."""
    plan = _Plan(roof={"ridge_elevation_mm": _measured(5200, "reviewer")})
    house = await _house(db_sessionmaker, fake_clock, plan)
    await assemble_sets(db_sessionmaker, fake_clock)
    view_id = house.floors[0].view_id
    entry = (await _assembly(db_sessionmaker, house))[view_id]
    assert entry["hits"] == [{"code": "M-04", "level": "warning", "floorRefs": [view_id], "values": [5200, 4790]}]


# ---------------------------------------------------------------- phần phụ
@pytest.mark.parametrize(
    "building",
    [
        None,
        {},
        {"confirmed": {"schemaVersion": 2, "proposal": {}}},
        {"confirmed": {"proposal": {}}},
        {"confirmed": "rac"},
        {"confirmed": {"schemaVersion": 1, "proposal": {"roofs": "rac"}}},
    ],
)
def test_frozen_proposal_treats_an_unreadable_snapshot_as_absent(building: Any) -> None:
    """Không có, sai `schemaVersion`, hay không còn khớp mô hình → `None` (tác vụ bỏ qua bộ, route đọc tính lại)."""
    assert frozen_proposal(building, "dws_x") is None


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        (None, None),
        ({}, None),
        ({"criticalChecks": ["ROOMS_WITHOUT_DOOR"]}, None),
        ({"criticalChecks": ["WALL_FRAGMENTS"]}, "ROOF_SHAPE_COMPLEX"),
        ({"criticalChecks": "OPEN_ENVELOPE"}, None),  # hỏng dạng: không phải danh sách
        ({"criticalChecks": [1, None, "OPEN_ENVELOPE"]}, "ROOF_SHAPE_COMPLEX"),
    ],
)
def test_envelope_refusal_reads_the_quality_checks_of_the_run(summary: Any, expected: str | None) -> None:
    """M-15: hai mã kiểm bao che làm phòng không tin được; mọi thứ khác để hình học tự quyết."""
    assert assembly.envelope_refusal(summary) == expected


def test_schedule_is_registered_once_a_minute() -> None:
    """Lịch `default.drawing_set.assemble` chạy mỗi 60 giây (sàn của `periodic`) trên hàng `default`."""
    entry = next(item for item in schedule_entries() if item.name == assembly.ASSEMBLE_TASK)
    assert (entry.every.total_seconds(), entry.function) == (60, jobs.assemble_drawing_sets.__name__)


async def _on_fresh_engine[ResultT](db_url: str, work: Callable[[Maker], Awaitable[ResultT]]) -> ResultT:
    """Chạy `work` trên engine riêng của vòng `asyncio.run` hiện tại (test khói là test đồng bộ)."""
    engine = create_engine(DatabaseSettings(database_url=db_url, db_connect_timeout_s=int(GATE_CONNECT_TIMEOUT_S)))
    try:
        return await work(create_sessionmaker(engine))
    finally:
        await engine.dispose()


def test_assemble_drawing_sets_smoke(
    db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test khói: gọi chính hàm lịch (giờ thật, `worker_sessionmaker()`); lượt đầu dựng mái và ghi log, lượt hai im."""
    house = asyncio.run(_on_fresh_engine(db_url, lambda maker: _house(maker, SystemClock())))
    monkeypatch.setenv("DATABASE_URL", db_url)
    reset_database_settings_cache()
    caplog.set_level(logging.INFO, logger="apps.api.drawing_sets.jobs")
    try:
        jobs.assemble_drawing_sets()
        jobs.assemble_drawing_sets()
    finally:
        reset_database_settings_cache()
    document = asyncio.run(_on_fresh_engine(db_url, lambda maker: _document(maker, house.floors[0])))
    assert len(document.layer.roofs) == 1
    logged = [record.__dict__["floors"] for record in caplog.records if record.msg == "drawing_sets_assembled"]
    assert logged == [{"BUILT": 1}]


@pytest.mark.parametrize("broken", ["assemble", "stack"])
def test_assemble_drawing_sets_runs_every_step_when_one_raises(monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    """Review PR 147 finding 1: bước ráp mái (hay chồng tầng) ném lỗi lạ → các bước sau của hàm lịch vẫn chạy trong
    chu kỳ đó, rồi lỗi nổi lên (R-16)."""
    calls: list[str] = []

    def step(name: str) -> Callable[..., Awaitable[Counter[str]]]:
        """Bước giả: ghi tên, ném khi là bước `broken`."""

        async def run(*_: object) -> Counter[str]:
            """Một lượt của bước giả."""
            calls.append(name)
            if name == broken:
                raise TypeError(name)
            return Counter()

        return run

    monkeypatch.setattr(jobs, "worker_sessionmaker", lambda: None)
    for name, attr in (("assemble", "assemble_sets"), ("stack", "stack_sets"), ("lower", "roof_lower_floors")):
        monkeypatch.setattr(jobs, attr, step(name))
    with pytest.raises(TypeError, match=broken):
        jobs.assemble_drawing_sets()
    assert calls == ["assemble", "stack", "lower"]


@pytest.mark.parametrize(("code", "again"), [("BUILT", 1), ("NO_LOWER_ROOF", 0)])
def test_assemble_drawing_sets_restacks_after_writing_a_lower_roof(
    monkeypatch: pytest.MonkeyPatch, code: str, again: int
) -> None:
    """Mái tầng thấp vừa ghi làm độ dời vừa lưu thành cũ → chồng lại trong cùng chu kỳ; không ghi mái thì thôi."""
    calls: list[str] = []

    async def stack(*_: object) -> Counter[str]:
        """Bước chồng tầng giả."""
        calls.append("stack")
        return Counter()

    async def quiet(*_: object) -> Counter[str]:
        """Bước ráp mái chính giả, không có việc."""
        return Counter()

    async def lower(*_: object) -> Counter[str]:
        """Bước mái tầng thấp giả, trả một tầng mang mã `code`."""
        calls.append("lower")
        return Counter({code: 1})

    monkeypatch.setattr(jobs, "worker_sessionmaker", lambda: None)
    for attr, run in (("assemble_sets", quiet), ("stack_sets", stack), ("roof_lower_floors", lower)):
        monkeypatch.setattr(jobs, attr, run)
    jobs.assemble_drawing_sets()
    assert calls == ["stack", "lower"] + ["stack"] * again
