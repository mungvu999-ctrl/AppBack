"""Mái tầng thấp của lịch `drawing_set.assemble` (NHA-12, thiết kế §2.C Câu 3, luật X-06/M-11/M-14) — Postgres thật.

Bộ `confirmed` dựng bằng helper của `test_set_assembly.py` (mỗi tầng một phòng, một tường dày 200 mm). Kết quả chồng
tầng (`building.stacking`) được ghi thẳng đúng hình dạng NHA-11a lưu, nên test không chạy phép chồng (CPU cỡ giây) mà
vẫn đi đúng đường đọc của bước mái tầng thấp. Người dùng ghi bằng `write_layer` thật (đường #35).
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets import jobs, lower_roofs
from apps.api.drawing_sets.lower_roofs import roof_lower_floors
from apps.api.drawing_sets.tests.test_set_assembly import (
    RECT,
    _document,
    _frozen,
    _hand_drawn,
    _House,
    _house,
    _human_write,
    _Plan,
    _spec,
)
from packages.core.clock import Clock, SystemClock
from packages.db.engine import GATE_CONNECT_TIMEOUT_S, create_engine, create_sessionmaker
from packages.db.models.drawing_sets import DrawingSetRow
from packages.db.models.floors import FloorRow
from packages.db.models.spatial import FloorDocumentRow
from packages.db.settings import DatabaseSettings, reset_database_settings_cache
from packages.domain.drawing_set.assembly import roof_id
from packages.domain.drawing_set.rules import x06_shift
from packages.domain.drawing_set.stacking import FloorStack
from packages.testing.fixtures.clock import FakeClock

Maker = async_sessionmaker[AsyncSession]
LOWER = ((0, 0), (8000, 0), (8000, 9000), (0, 9000))  # tầng trên `RECT` 8 x 6 m hở dải 3 m phía sau
L_PORCH = ((0, 0), (12000, 0), (12000, 9000), (0, 9000))  # hở hình chữ L: cần hai tấm bằng
DEEP = ((0, 0), (8000, 0), (8000, 12000), (0, 12000))  # với độ dời (0, 3000): hở trước và sau


async def _lower_house(maker: Maker, clock: Clock, lower: Sequence[tuple[int, int]] = LOWER, **plan: Any) -> _House:
    """Bộ hai tầng (tầng dưới `lower`, tầng trên `RECT`); bản đóng băng chỉ mang mái của tầng trên, mục chồng tầng tin
    được với độ dời (0, 0) tính trên `revision` (1, 1). `plan` ghi đè `_Plan` của tầng dưới."""
    house = await _house(maker, clock, _Plan(outline=lower, **plan), _Plan())
    await _set_stack(maker, house)
    return house


async def _set_stack(
    maker: Maker,
    house: _House,
    *,
    revisions: tuple[int, int] = (1, 1),
    shift: tuple[int, int] | None = (0, 0),
    confidence: float = 0.9,
    error: str | None = None,
) -> None:
    """Ghi (đè) bản đóng băng và mục chồng tầng của tầng trên, giữ `lowerRoofs` đã lưu; X-06 khi độ tin < 0,7 hay
    không có độ dời."""
    lower, upper = house.floors
    refs = (lower.view_id, upper.view_id)
    hit = x06_shift(refs, confidence, 0) if shift is not None else x06_shift(refs, 0.0, 0)
    entry = FloorStack(
        lower_ref=lower.view_id,
        revisions=revisions,
        shift_mm=shift,
        confidence=confidence,
        basis=None if shift is None else "mask",
        hits=() if hit is None else (hit,),
        error=error,
    )
    async with maker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        stacking = {upper.view_id: entry.model_dump(mode="json", by_alias=True)}
        row.building = {**(row.building or {}), **_frozen([_spec(upper.view_id, _Plan())]), "stacking": stacking}
        await db.commit()


async def _lower_roofs(maker: Maker, house: _House) -> dict[str, Any]:
    """`building.lowerRoofs` của bộ đọc lại bằng session mới (rỗng khi chưa có)."""
    async with maker() as db:
        building = (await db.execute(select(DrawingSetRow.building).where(DrawingSetRow.id == house.set_id))).scalar()
    return dict((building or {}).get("lowerRoofs") or {})


async def _entry(maker: Maker, house: _House) -> dict[str, Any]:
    """Kết quả mái tầng thấp của tầng dưới."""
    return dict((await _lower_roofs(maker, house))[house.floors[0].view_id])


async def test_roof_lower_floors_builds_a_flat_roof_over_the_uncovered_part(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Cặp tin được, tầng dưới rộng hơn → đúng một mái bằng AI chưa duyệt phủ dải hở; tầng trên không bị chạm."""
    house = await _lower_house(db_sessionmaker, fake_clock)
    lower, upper = house.floors
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})

    document = await _document(db_sessionmaker, lower)
    (roof,) = document.layer.roofs
    assert (roof.id, roof.source, roof.reviewed, roof.edited) == (roof_id(lower.row.pk, lower=True), "ai", False, False)
    assert (roof.level_id, roof.confidence) == (lower.row.level_id, 0.3)
    assert [(node["type"], node.get("roofType")) for node in roof.nodes] == [("roof", None), ("roof-segment", "flat")]
    assert roof.nodes[0]["position"] == pytest.approx([4.0, 3.0, 7.6])  # dải y 6100..9100, diềm ở đỉnh tường 3000
    assert (roof.nodes[1]["width"], roof.nodes[1]["depth"], roof.nodes[1]["overhang"]) == pytest.approx((8.2, 3.0, 0))
    entry = await _entry(db_sessionmaker, house)
    assert (entry["code"], entry["upperRef"], entry["stackRevisions"], entry["shiftMm"]) == (
        "BUILT",
        upper.view_id,
        [1, 1],
        [0, 0],
    )
    assert (entry["revision"], entry["roofIds"], entry["hits"]) == (document.revision, [roof.id], [])
    assert (await _document(db_sessionmaker, upper)).layer.roofs == ()


async def test_roof_lower_floors_is_idempotent_and_skips_floors_out_of_scope(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Chạy lại không đổi gì; lượt ghi mái làm mục chồng tầng cũ → chờ; tính lại → tới lượt một lần, không ghi.

    Không tới lượt: bộ chưa xác nhận, không có bản đóng băng, tầng dưới mang `RoofSpec`, lượt chạy tầng dưới chưa xong.
    """
    house = await _lower_house(db_sessionmaker, fake_clock)
    await roof_lower_floors(db_sessionmaker, fake_clock)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter()
    written = (await _document(db_sessionmaker, house.floors[0])).revision
    await _set_stack(db_sessionmaker, house, revisions=(written, 1))  # bước chồng tầng tính lại sau lượt ghi mái
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    assert (await _document(db_sessionmaker, house.floors[0])).revision == written
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter()

    idle = [
        await _lower_house(db_sessionmaker, fake_clock),
        await _lower_house(db_sessionmaker, fake_clock),
        await _lower_house(db_sessionmaker, fake_clock),
        await _lower_house(db_sessionmaker, fake_clock, run_status="running"),
    ]
    async with db_sessionmaker() as db:
        rows = {
            row.id: row
            for row in (
                await db.execute(select(DrawingSetRow).where(DrawingSetRow.id.in_([item.set_id for item in idle])))
            ).scalars()
        }
        rows[idle[0].set_id].status = "review"
        rows[idle[1].set_id].building = {"stacking": rows[idle[1].set_id].building["stacking"]}
        both = [_spec(floor.view_id, _Plan()) for floor in idle[2].floors]
        rows[idle[2].set_id].building = {**rows[idle[2].set_id].building, **_frozen(both)}
        await db.commit()
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter()
    for item in idle:
        assert (await _document(db_sessionmaker, item.floors[0])).layer.roofs == ()


@pytest.mark.parametrize(
    "stack",
    [
        {"shift": None, "confidence": 0.0},  # không trả lời
        {"confidence": 0.5},  # có độ dời nhưng độ tin < 0,7
        {"shift": None, "confidence": 0.0, "error": "ValueError"},  # mục đánh dấu hỏng
    ],
)
async def test_x06_pairs_get_no_lower_roof_only_a_hint(
    db_sessionmaker: Maker, fake_clock: FakeClock, stack: dict[str, Any]
) -> None:
    """X-06: không mái tầng thấp, mã `SHIFT_UNTRUSTED`, gợi ý M-14 vẽ tay (khung bao tầng dưới sâu hơn 3 m)."""
    house = await _lower_house(db_sessionmaker, fake_clock)
    await _set_stack(db_sessionmaker, house, **stack)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"SHIFT_UNTRUSTED": 1})
    assert (await _document(db_sessionmaker, house.floors[0])).layer.roofs == ()
    entry = await _entry(db_sessionmaker, house)
    refs = [floor.view_id for floor in house.floors]
    assert entry["hits"] == [{"code": "M-14", "level": "hint", "floorRefs": refs, "values": ["SHIFT_UNTRUSTED"]}]


async def test_x06_removes_an_untouched_lower_roof_and_hints_only_when_wider(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Độ dời thành không tin được sau khi đã dựng → mái AI chưa sửa bị gỡ. Hai tầng bằng nhau: không mái, không gợi ý.

    Tầng trên chưa có tài liệu (`revision` 0, lớp rỗng) cũng là X-06 không gợi ý.
    """
    house = await _lower_house(db_sessionmaker, fake_clock)
    await roof_lower_floors(db_sessionmaker, fake_clock)
    written = (await _document(db_sessionmaker, house.floors[0])).revision
    await _set_stack(db_sessionmaker, house, revisions=(written, 1), confidence=0.5)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"SHIFT_UNTRUSTED": 1})
    assert (await _document(db_sessionmaker, house.floors[0])).layer.roofs == ()

    same = await _lower_house(db_sessionmaker, fake_clock, RECT)
    same_untrusted = await _lower_house(db_sessionmaker, fake_clock, RECT)
    await _set_stack(db_sessionmaker, same_untrusted, confidence=0.5)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"NO_LOWER_ROOF": 1, "SHIFT_UNTRUSTED": 1})
    assert (await _entry(db_sessionmaker, same))["hits"] == []
    assert (await _entry(db_sessionmaker, same_untrusted))["hits"] == []

    bare = await _lower_house(db_sessionmaker, fake_clock)
    async with db_sessionmaker() as db:
        await db.execute(delete(FloorDocumentRow).where(FloorDocumentRow.floor_pk == bare.floors[1].row.pk))
        await db.commit()
    await _set_stack(db_sessionmaker, bare, revisions=(1, 0), shift=None, confidence=0.0)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"SHIFT_UNTRUSTED": 1})
    assert (await _entry(db_sessionmaker, bare))["hits"] == []


async def test_lower_roof_follows_the_shift_and_the_floor_height(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Độ dời đổi → dựng lại đúng dải hở mới, cùng id; chiều cao tầng dưới đổi → diềm đi theo đỉnh tường."""
    house = await _lower_house(db_sessionmaker, fake_clock)
    await roof_lower_floors(db_sessionmaker, fake_clock)
    first = (await _document(db_sessionmaker, house.floors[0])).layer.roofs[0]
    written = (await _document(db_sessionmaker, house.floors[0])).revision
    await _set_stack(db_sessionmaker, house, revisions=(written, 1), shift=(0, 3000))
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (moved,) = (await _document(db_sessionmaker, house.floors[0])).layer.roofs
    assert moved.id == first.id
    assert moved.nodes[0]["position"] == pytest.approx([4.0, 3.0, 1.4])  # dải y -100..2900

    async with db_sessionmaker() as db:
        await db.execute(update(FloorRow).where(FloorRow.pk == house.floors[0].row.pk).values(height_mm=3300))
        await db.commit()
    written = (await _document(db_sessionmaker, house.floors[0])).revision
    await _set_stack(db_sessionmaker, house, revisions=(written, 1), shift=(0, 3000))
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    (raised,) = (await _document(db_sessionmaker, house.floors[0])).layer.roofs
    assert raised.nodes[0]["position"] == pytest.approx([4.0, 3.3, 1.4])


@pytest.mark.parametrize(
    ("lower", "shift", "reason"),
    [(DEEP, (0, 3000), "split"), (L_PORCH, (0, 0), "ROOF_SHAPE_COMPLEX")],
)
async def test_lower_roof_refuses_shapes_one_flat_roof_cannot_cover(
    db_sessionmaker: Maker, fake_clock: FakeClock, lower: Sequence[tuple[int, int]], shift: tuple[int, int], reason: str
) -> None:
    """Hở trước và sau (hai mái) hay hở hình chữ L (mái bằng hai tấm, chưa dựng ở nhánh này) → không mái, gợi ý M-14."""
    house = await _lower_house(db_sessionmaker, fake_clock, lower)
    await _set_stack(db_sessionmaker, house, shift=shift)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"ROOF_SHAPE_COMPLEX": 1})
    assert (await _document(db_sessionmaker, house.floors[0])).layer.roofs == ()
    assert [hit["values"] for hit in (await _entry(db_sessionmaker, house))["hits"]] == [[reason]]


async def test_lower_roof_refuses_untrusted_rooms_and_missing_walls(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """M-15: lượt chạy tầng dưới mang `OPEN_ENVELOPE` → `ROOF_SHAPE_COMPLEX`; tầng dưới không còn tường hay phòng →
    `NO_WALLS`; cả hai không kèm gợi ý."""
    leaky = await _lower_house(db_sessionmaker, fake_clock, checks=("OPEN_ENVELOPE",))
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"ROOF_SHAPE_COMPLEX": 1})
    assert (await _entry(db_sessionmaker, leaky))["hits"] == []

    for change in ({"walls": ()}, {"rooms": ()}):
        bare = await _lower_house(db_sessionmaker, fake_clock)
        await _human_write(db_sessionmaker, bare, bare.floors[0], fake_clock, **change)
        await _set_stack(db_sessionmaker, bare, revisions=(2, 1))
        assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"NO_WALLS": 1})


async def test_lower_roof_never_overwrites_a_person_or_comes_back_after_removal(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """M-11: tầng dưới có mái người vẽ → `ROOF_KEPT`, máy không thêm mái; mái tầng thấp người đã xoá không tạo lại."""
    drawn = await _lower_house(db_sessionmaker, fake_clock)
    hand = _hand_drawn(drawn.floors[0].row.level_id)
    await _human_write(db_sessionmaker, drawn, drawn.floors[0], fake_clock, roofs=(hand,))
    await _set_stack(db_sessionmaker, drawn, revisions=(2, 1))
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"ROOF_KEPT": 1})
    assert (await _document(db_sessionmaker, drawn.floors[0])).layer.roofs == (hand,)

    removed = await _lower_house(db_sessionmaker, fake_clock)
    await roof_lower_floors(db_sessionmaker, fake_clock)
    await _human_write(db_sessionmaker, removed, removed.floors[0], fake_clock, roofs=())
    written = (await _document(db_sessionmaker, removed.floors[0])).revision
    await _set_stack(db_sessionmaker, removed, revisions=(written, 1), shift=(0, 3000))
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"USER_REMOVED": 1})
    assert (await _document(db_sessionmaker, removed.floors[0])).layer.roofs == ()


async def test_settle_skips_work_that_went_away_under_the_lock(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Việc đã chọn mà lúc khoá không còn → `SKIPPED`, không ghi: tài liệu đổi (mục chồng tầng cũ), mục chồng tầng vắng,
    tầng dưới nay mang `RoofSpec`, bộ rời `confirmed`."""
    houses = [await _lower_house(db_sessionmaker, fake_clock) for _ in range(4)]
    async with db_sessionmaker() as db:
        due = {item.set_id: item for item in await lower_roofs._plan(db, 10, 100, 100)}
    assert set(due) >= {house.set_id for house in houses}
    await _human_write(db_sessionmaker, houses[0], houses[0].floors[0], fake_clock, rooms=())
    async with db_sessionmaker() as db:
        rows = {
            row.id: row
            for row in (
                await db.execute(select(DrawingSetRow).where(DrawingSetRow.id.in_([h.set_id for h in houses[1:]])))
            ).scalars()
        }
        rows[houses[1].set_id].building = {**rows[houses[1].set_id].building, "stacking": {}}
        both = [_spec(floor.view_id, _Plan()) for floor in houses[2].floors]
        rows[houses[2].set_id].building = {**rows[houses[2].set_id].building, **_frozen(both)}
        rows[houses[3].set_id].status = "review"
        await db.commit()
    for house in houses:
        async with db_sessionmaker() as db:
            assert await lower_roofs._settle(db, due[house.set_id], fake_clock) == "SKIPPED"
            await db.commit()
        assert await _lower_roofs(db_sessionmaker, house) == {}


async def test_roof_lower_floors_respects_the_batch_and_the_caps(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Lô 1 → một tầng mỗi lượt; chạm trần bộ hay trần dòng → cảnh báo; tầng bị trần cắt chỉ chờ, không ghi sai."""
    await _lower_house(db_sessionmaker, fake_clock)
    await _lower_house(db_sessionmaker, fake_clock)
    assert await roof_lower_floors(db_sessionmaker, fake_clock, row_cap=1) == Counter()
    assert "drawing_set_lower_roof_rows_capped" in caplog.text
    assert await roof_lower_floors(db_sessionmaker, fake_clock, batch=1, set_cap=1) == Counter({"BUILT": 1})
    assert "drawing_set_lower_roof_sets_capped" in caplog.text
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})


async def test_roof_lower_floors_counts_a_broken_floor_as_failed(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Kết quả đã lưu không đọc được → `FAILED` kèm log; tầng khác vẫn được ráp."""
    broken = await _lower_house(db_sessionmaker, fake_clock)
    await _lower_house(db_sessionmaker, fake_clock)
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == broken.set_id))).scalar_one()
        row.building = {**row.building, "lowerRoofs": {broken.floors[0].view_id: {"code": "BUILT"}}}
        await db.commit()
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1, "FAILED": 1})
    assert "drawing_set_lower_roof_failed" in caplog.text


def test_roof_lower_floors_smoke(
    db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test khói: chính hàm lịch `drawing_set.assemble` (giờ thật, `worker_sessionmaker()`) dựng mái tầng thấp, ghi log.

    Bản đóng băng không mang mái nào và mục chồng tầng đã tính trên đúng `revision`, nên lượt ráp mái và bước chồng tầng
    không đổi gì; chỉ bước mái tầng thấp có việc.
    """

    async def seed() -> None:
        """Bộ hai tầng trên engine riêng của vòng `asyncio.run` này."""
        engine = create_engine(DatabaseSettings(database_url=db_url, db_connect_timeout_s=int(GATE_CONNECT_TIMEOUT_S)))
        try:
            maker = create_sessionmaker(engine)
            house = await _lower_house(maker, SystemClock())
            async with maker() as db:
                row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
                row.building = {**row.building, **_frozen([])}
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed())
    monkeypatch.setenv("DATABASE_URL", db_url)
    reset_database_settings_cache()
    caplog.set_level(logging.INFO, logger="apps.api.drawing_sets.jobs")
    try:
        jobs.assemble_drawing_sets()
    finally:
        reset_database_settings_cache()
    logged = [record.__dict__["floors"] for record in caplog.records if record.msg == "drawing_sets_lower_roofs"]
    assert logged == [{"BUILT": 1}]
