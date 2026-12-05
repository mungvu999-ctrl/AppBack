"""Bước chồng tầng của lịch `drawing_set.assemble` (NHA-11a, thiết kế §3 "Nhóm X") — Postgres thật.

Bộ `confirmed` dựng thẳng bằng factory, pipeline không chạy: tài liệu tầng (căn nhà mẫu của
`packages/testing/factories/stacking.py`) và dòng lượt chạy đặt sẵn như sau khi pipeline xong. Gọi lõi `stack_sets` với
sessionmaker của test; test khói cuối tệp gọi chính hàm lịch.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import cv2
import pytest
from shapely.errors import GEOSException
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets import jobs, stacking
from apps.api.drawing_sets.stacking import stack_sets
from packages.core.clock import Clock, SystemClock
from packages.core.ids import new_id
from packages.db.engine import GATE_CONNECT_TIMEOUT_S, create_engine, create_sessionmaker
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.drawings import PipelineRunRow, UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.spatial import FloorDocumentRow
from packages.db.settings import DatabaseSettings, reset_database_settings_cache
from packages.domain.drawing_set.stacking import UNCHECKABLE, FloorStack
from packages.domain.spatial.model import Axis, SpatialLayer
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawing_sets import make_drawing_set, make_set_file, make_set_view
from packages.testing.factories.drawings import make_upload
from packages.testing.factories.floors import make_floor
from packages.testing.factories.projects import make_project
from packages.testing.factories.spatial import make_floor_document
from packages.testing.factories.stacking import HOUSE_WALLS, house
from packages.testing.fixtures.clock import FakeClock

Maker = async_sessionmaker[AsyncSession]
SHIFT = (1200, -800)


@dataclass(frozen=True)
class _Storey:
    """Một tầng của bộ thử: lớp và trục (`None` = chưa có tài liệu), trạng thái lượt chạy, dòng mặt cắt hay không.

    `elevation`: cốt tầng (mặc định 3 m x thứ tự). `floor_of`: chỉ số tầng đã dựng mà hình này trỏ vào (hai hình một
    tầng) — khi đó không dựng tầng mới.
    """

    floor: tuple[SpatialLayer, tuple[Axis, ...]] | None
    run_status: str | None = "completed"
    section: bool = False
    elevation: int | None = None
    floor_of: int | None = None


@dataclass(frozen=True)
class _Set:
    """Bộ `confirmed` đã commit: id, hình đại diện và dòng tầng theo thứ tự `storeys`."""

    set_id: str
    view_ids: tuple[str, ...]
    floor_pks: tuple[int, ...]


def _storey(index: int, *, dx: int = 0, dy: int = 0, **kwargs: Any) -> _Storey:
    """Tầng thứ `index` của căn nhà mẫu dời (dx, dy); id mang hậu tố theo `index` (id duy nhất trong dự án)."""
    return _Storey(house(f"L-000000000{index}", dx=dx, dy=dy, suffix=f"S{index}", **kwargs))


def _upper(index: int, **kwargs: Any) -> _Storey:
    """Tầng trên dời `-SHIFT` so với tầng dưới: độ dời đúng là `SHIFT`."""
    return _storey(index, dx=-SHIFT[0], dy=-SHIFT[1], **kwargs)


async def _add_set(maker: Maker, clock: Clock, *storeys: _Storey) -> _Set:
    """Bộ `confirmed` mỗi `storey` một tầng (cốt tăng dần 3 m), lượt tải, lượt chạy, hình có đích.

    Mặt cắt: dòng tầng `is_section`, hình đích `section`.
    """
    async with maker() as db:
        user = await make_user(db)
        project = await make_project(db, owner=user)
        drawing_set = await make_drawing_set(db, project=project, status="confirmed")
        file = await make_set_file(db, drawing_set=drawing_set, status="complete")
        views, pks = [], []
        floors: list[FloorRow] = []
        for ord_, storey in enumerate(storeys):
            if storey.floor_of is not None:
                floor = floors[storey.floor_of]
            else:
                floor = await make_floor(db, project=project)
                elevation = 3000 * ord_ if storey.elevation is None else storey.elevation
                floor.elevation_mm, floor.is_section = (0, True) if storey.section else (elevation, False)
            floors.append(floor)
            if storey.floor is not None and storey.floor_of is None:
                layer, axes = storey.floor
                await make_floor_document(db, floor_pk=floor.pk, layer=layer, axes=axes, revision=1, clock=clock)
            upload = await make_upload(db, project=project, floor=floor, status="complete")
            if storey.run_status is not None:
                db.add(
                    PipelineRunRow(
                        id=new_id("run", SystemClock()),
                        upload_id=upload.id,
                        floor_pk=floor.pk,
                        status=storey.run_status,
                        current_step="qualityCheck",
                        progress_percent=100,
                    )
                )
            view = await make_set_view(
                db,
                file=file,
                ord=ord_,
                kind="section" if storey.section else "plan",
                kind_confidence=1.0,
                target_mode="section" if storey.section else "newFloor",
                new_floor_id=floor.level_id,
                new_floor_name="Tầng",
                upload_id=upload.id,
            )
            views.append(view.id)
            pks.append(floor.pk)
        await db.commit()
        return _Set(drawing_set.id, tuple(views), tuple(pks))


async def _stacking(maker: Maker, item: _Set) -> dict[str, Any]:
    """`building.stacking` của bộ đọc lại bằng session mới (rỗng khi chưa có)."""
    async with maker() as db:
        building = (await db.execute(select(DrawingSetRow.building).where(DrawingSetRow.id == item.set_id))).scalar()
    return dict((building or {}).get("stacking") or {})


async def _bump(maker: Maker, floor_pk: int) -> None:
    """Tăng `revision` tài liệu của một tầng thêm một (như một lượt ghi)."""
    async with maker() as db:
        await db.execute(
            update(FloorDocumentRow)
            .where(FloorDocumentRow.floor_pk == floor_pk)
            .values(revision=FloorDocumentRow.revision + 1)
        )
        await db.commit()


async def _set_building(maker: Maker, item: _Set, building: dict[str, Any]) -> None:
    """Ghi đè `building` của bộ."""
    async with maker() as db:
        await db.execute(update(DrawingSetRow).where(DrawingSetRow.id == item.set_id).values(building=building))
        await db.commit()


def _near(shift: Sequence[int] | None, expected: tuple[int, int]) -> bool:
    """Độ dời lưu cách đáp án ≤ 50 mm mỗi trục."""
    return shift is not None and all(abs(got - want) <= 50 for got, want in zip(shift, expected, strict=True))


async def test_stack_sets_stores_the_shift_between_two_floors(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Hai tầng dời nhau `SHIFT` → `building.stacking[<tầng trên>]` mang độ dời đúng, độ tin cao, không vi phạm."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    stored = await _stacking(db_sessionmaker, item)
    assert list(stored) == [item.view_ids[1]]
    entry = FloorStack.model_validate(stored[item.view_ids[1]])
    assert (entry.lower_ref, entry.revisions, entry.basis, entry.conflict) == (item.view_ids[0], (1, 1), "mask", ())
    assert _near(entry.shift_mm, SHIFT)
    assert entry.confidence >= 0.9
    assert (entry.hits, entry.unchecked) == ((), UNCHECKABLE)


async def test_stack_sets_is_idempotent_and_follows_document_changes(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Chạy lại không đổi gì; tài liệu một tầng đổi `revision` → cặp đó tính lại đúng một lần."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    await stack_sets(db_sessionmaker)
    before = await _stacking(db_sessionmaker, item)
    assert await stack_sets(db_sessionmaker) == Counter()
    assert await _stacking(db_sessionmaker, item) == before

    await _bump(db_sessionmaker, item.floor_pks[1])
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    assert (await _stacking(db_sessionmaker, item))[item.view_ids[1]]["revisions"] == [1, 2]
    assert await stack_sets(db_sessionmaker) == Counter()
    await _bump(db_sessionmaker, item.floor_pks[0])  # tầng dưới đổi cũng làm cặp tính lại
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    assert (await _stacking(db_sessionmaker, item))[item.view_ids[1]]["revisions"] == [2, 2]


async def test_stack_sets_one_broken_floor_does_not_block_other_pairs(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Tài liệu tầng 2 hỏng → hai cặp chạm nó `FAILED` kèm log và được thử lại; cặp 3-4 vẫn được lưu."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _storey(2), _storey(3), _upper(4))
    async with db_sessionmaker() as db:
        await db.execute(
            update(FloorDocumentRow).where(FloorDocumentRow.floor_pk == item.floor_pks[1]).values(document={"x": 1})
        )
        await db.commit()
    assert await stack_sets(db_sessionmaker) == Counter({"FAILED": 2, "TRUSTED": 1})
    assert "drawing_set_stack_pair_failed" in caplog.text
    stored = await _stacking(db_sessionmaker, item)
    assert sorted(stored) == sorted(item.view_ids[1:])
    marker = FloorStack.model_validate(stored[item.view_ids[1]])
    assert (marker.error, marker.shift_mm, marker.revisions) == ("DocumentCorruptError", None, (1, 1))
    assert [hit.code for hit in marker.hits] == ["X-06"]
    # mục đánh dấu hỏng: không thử lại mỗi chu kỳ, chỉ khi tài liệu đổi
    assert await stack_sets(db_sessionmaker) == Counter()
    await _bump(db_sessionmaker, item.floor_pks[1])
    assert await stack_sets(db_sessionmaker) == Counter({"FAILED": 2})


async def test_stack_sets_skips_section_rows_and_waits_for_running_floors(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Dòng mặt cắt không vào thứ tự tầng; tầng có lượt chạy chưa xong (hay chưa có) giữ chỗ nhưng chưa được chồng."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _Storey(None, section=True), _upper(2))
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    assert (await _stacking(db_sessionmaker, item))[item.view_ids[2]]["lowerRef"] == item.view_ids[0]

    waiting = await _add_set(
        db_sessionmaker,
        fake_clock,
        _storey(1),
        _Storey(_storey(2).floor, run_status="running"),
        _Storey(_storey(3).floor, run_status=None),
        _upper(4),
    )
    assert await stack_sets(db_sessionmaker) == Counter()
    assert await _stacking(db_sessionmaker, waiting) == {}


async def test_stack_sets_ignores_sets_that_are_not_confirmed(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Bộ đang duyệt hay đã xoá không được chồng."""
    review = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    gone = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    async with db_sessionmaker() as db:
        await db.execute(update(DrawingSetRow).where(DrawingSetRow.id == review.set_id).values(status="review"))
        await db.execute(
            update(DrawingSetRow).where(DrawingSetRow.id == gone.set_id).values(deleted_at=fake_clock.now())
        )
        await db.commit()
    assert await stack_sets(db_sessionmaker) == Counter()


async def test_stack_sets_stores_x_rule_violations(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Tường chịu lực tầng trên không có gối đỡ → X-02 lưu trong `hits` cạnh độ dời tin được."""
    moved = [(a, b, k, t) if k != "loadBearing" else ((10000, 0), (10000, 9000), k, t) for a, b, k, t in HOUSE_WALLS]
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2, walls=moved))
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    entry = FloorStack.model_validate((await _stacking(db_sessionmaker, item))[item.view_ids[1]])
    assert [(hit.code, hit.floor_refs, hit.values[1]) for hit in entry.hits] == [("X-02", item.view_ids, "loadBearing")]
    assert entry.support_basis == "loadBearing"


async def test_stack_sets_marks_a_floor_without_a_document_untrusted(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Tầng trên chưa có tài liệu (lớp rỗng) → không trả lời: X-06, X-01…X-03 chưa kiểm, `revision` lưu là 0."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _Storey(None))
    assert await stack_sets(db_sessionmaker) == Counter({"UNTRUSTED": 1})
    entry = FloorStack.model_validate((await _stacking(db_sessionmaker, item))[item.view_ids[1]])
    assert (entry.shift_mm, entry.confidence, entry.basis, entry.revisions) == (None, 0.0, None, (1, 0))
    assert [hit.code for hit in entry.hits] == ["X-06"]
    assert entry.unchecked == ("X-01", "X-02", "X-03", *UNCHECKABLE)


async def test_stack_sets_drops_entries_of_floors_that_left_the_set(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Mục của hình không còn là tầng trên của cặp nào bị bỏ khi ghi; phần khác của `building` giữ nguyên."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    await _set_building(db_sessionmaker, item, {"assembly": {"x": 1}, "stacking": {"dwv_gone": {"lowerRef": "y"}}})
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    assert list(await _stacking(db_sessionmaker, item)) == [item.view_ids[1]]
    async with db_sessionmaker() as db:
        building = (await db.execute(select(DrawingSetRow.building).where(DrawingSetRow.id == item.set_id))).scalar()
    assert building is not None
    assert building["assembly"] == {"x": 1}


async def test_stack_sets_respects_the_batch_and_the_row_cap(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Trần cặp mỗi lượt; trần dòng cắt ngang một bộ thì bộ đó để lượt sau (không ghép cặp trên nửa bộ)."""
    first = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    second = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    assert await stack_sets(db_sessionmaker, row_cap=3) == Counter({"TRUSTED": 1})
    assert await _stacking(db_sessionmaker, second) == {}
    assert await stack_sets(db_sessionmaker, batch=1) == Counter({"TRUSTED": 1})
    assert list(await _stacking(db_sessionmaker, second)) == [second.view_ids[1]]
    assert list(await _stacking(db_sessionmaker, first)) == [first.view_ids[1]]


async def test_stack_sets_row_cap_keeps_entries_of_sets_it_did_not_read(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Trần dòng cắt ngang một bộ: bộ đó và các bộ sau nó chưa được đọc, nên mục đã lưu của chúng giữ nguyên."""
    items = [await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2)) for _ in range(3)]
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 3})
    assert await stack_sets(db_sessionmaker, row_cap=3) == Counter()
    for item in items:
        assert list(await _stacking(db_sessionmaker, item)) == [item.view_ids[1]]


async def test_store_skips_a_set_that_left_confirmed(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Bộ rời `confirmed` giữa lúc chọn và lúc ghi → `SKIPPED`, không ghi gì."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    async with db_sessionmaker() as db:
        (pair,) = (await stacking._plan(db, 10, 100, 100)).pairs
    await _set_building(db_sessionmaker, item, {})
    async with db_sessionmaker() as db:
        await db.execute(update(DrawingSetRow).where(DrawingSetRow.id == item.set_id).values(status="review"))
        await db.commit()
    entry = stacking._measure(pair, None, None)
    async with db_sessionmaker() as db:
        assert await stacking._store(db, pair, entry) == "SKIPPED"
    assert await _stacking(db_sessionmaker, item) == {}


async def test_stack_sets_two_sweeps_at_once_store_one_entry(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Hai lượt chạy song song cùng cặp: khoá dòng bộ tuần tự hoá lượt ghi, kết quả đúng một mục."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    done = await asyncio.gather(stack_sets(db_sessionmaker), stack_sets(db_sessionmaker))
    # lượt hai chọn cặp trước hay sau khi lượt đầu ghi xong tuỳ vòng sự kiện: tính lại hay bỏ qua đều đúng
    assert sum(done, Counter()) in (Counter({"TRUSTED": 1}), Counter({"TRUSTED": 2}))
    stored = await _stacking(db_sessionmaker, item)
    assert list(stored) == [item.view_ids[1]]
    assert _near(stored[item.view_ids[1]]["shiftMm"], SHIFT)


def test_stack_sets_smoke(db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Test khói: chính hàm lịch `drawing_set.assemble` (giờ thật, `worker_sessionmaker()`) chồng hai tầng, ghi log."""

    async def seed() -> _Set:
        """Bộ hai tầng trên engine riêng của vòng `asyncio.run` này."""
        engine = create_engine(DatabaseSettings(database_url=db_url, db_connect_timeout_s=int(GATE_CONNECT_TIMEOUT_S)))
        try:
            return await _add_set(create_sessionmaker(engine), SystemClock(), _storey(1), _upper(2))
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
    logged = [record.__dict__["pairs"] for record in caplog.records if record.msg == "drawing_sets_stacked"]
    assert logged == [{"TRUSTED": 1}]


async def test_stack_sets_never_stacks_a_floor_onto_itself(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Hai hình trỏ cùng một tầng (DB lệch luật của `confirm.py`) → tầng đó tính một lần, cặp là tầng 1 → tầng 2."""
    item = await _add_set(
        db_sessionmaker, fake_clock, _storey(1), _Storey(None, run_status=None, floor_of=0), _upper(2)
    )
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    stored = await _stacking(db_sessionmaker, item)
    assert list(stored) == [item.view_ids[2]]
    assert stored[item.view_ids[2]]["lowerRef"] == item.view_ids[0]


@pytest.mark.parametrize("elevations", [(3000, 0), (0, 0)])
async def test_stack_sets_orders_floors_by_elevation_not_insertion(
    db_sessionmaker: Maker, fake_clock: FakeClock, elevations: tuple[int, int]
) -> None:
    """Hình tầng trên tạo trước: thứ tự theo cốt (cùng cốt thì theo `floor_order`), không theo thứ tự chèn."""
    top = replace(_upper(2), elevation=elevations[0])
    bottom = replace(_storey(1), elevation=elevations[1])
    item = await _add_set(db_sessionmaker, fake_clock, top, bottom)
    await stack_sets(db_sessionmaker)
    stored = await _stacking(db_sessionmaker, item)
    if elevations[0] > elevations[1]:
        assert stored[item.view_ids[0]]["lowerRef"] == item.view_ids[1]
    else:  # cùng cốt: tầng tạo trước có `floor_order` nhỏ hơn nên đứng dưới
        assert stored[item.view_ids[1]]["lowerRef"] == item.view_ids[0]


async def test_stack_sets_skips_excluded_views_and_deleted_floors(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Hình bị loại và tầng đã xoá không giữ chỗ: tầng 1 chồng thẳng lên tầng 3."""
    excluded = await _add_set(db_sessionmaker, fake_clock, _storey(1), _storey(2), _upper(3))
    deleted = await _add_set(db_sessionmaker, fake_clock, _storey(1), _storey(2), _upper(3))
    async with db_sessionmaker() as db:
        await db.execute(
            update(DrawingSetViewRow).where(DrawingSetViewRow.id == excluded.view_ids[1]).values(excluded=True)
        )
        await db.execute(
            update(FloorRow).where(FloorRow.pk == deleted.floor_pks[1]).values(deleted_at=fake_clock.now())
        )
        await db.commit()
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 2})
    for item in (excluded, deleted):
        stored = await _stacking(db_sessionmaker, item)
        assert list(stored) == [item.view_ids[2]]
        assert stored[item.view_ids[2]]["lowerRef"] == item.view_ids[0]


async def test_stack_sets_skips_a_floor_whose_drawing_was_removed(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """NO-885: tầng giữa đã gỡ bản vẽ (`uploads.removed_at`) không giữ chỗ: tầng 1 chồng thẳng lên tầng 3."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _storey(2), _upper(3))
    async with db_sessionmaker() as db:
        await db.execute(
            update(UploadRow).where(UploadRow.floor_pk == item.floor_pks[1]).values(removed_at=fake_clock.now())
        )
        await db.commit()
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    stored = await _stacking(db_sessionmaker, item)
    assert list(stored) == [item.view_ids[2]]
    assert stored[item.view_ids[2]]["lowerRef"] == item.view_ids[0]


async def _exclude(maker: Maker, view_id: str) -> None:
    """Loại một hình khỏi bộ."""
    async with maker() as db:
        await db.execute(update(DrawingSetViewRow).where(DrawingSetViewRow.id == view_id).values(excluded=True))
        await db.commit()


async def test_stack_sets_prunes_entries_when_no_pair_is_due(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Tầng trên cùng bị loại sau lượt chồng → mục của nó bị dọn dù không cặp nào tới lượt; bộ còn một tầng → rỗng."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _storey(2), _upper(3))
    await stack_sets(db_sessionmaker)
    await _exclude(db_sessionmaker, item.view_ids[2])
    assert await stack_sets(db_sessionmaker) == Counter({"PRUNED": 1})
    assert list(await _stacking(db_sessionmaker, item)) == [item.view_ids[1]]
    await _exclude(db_sessionmaker, item.view_ids[1])
    assert await stack_sets(db_sessionmaker) == Counter({"PRUNED": 1})
    assert await _stacking(db_sessionmaker, item) == {}
    assert await stack_sets(db_sessionmaker) == Counter()


async def test_stack_sets_a_poison_pair_does_not_starve_a_later_set(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Lô một cặp: cặp hỏng của bộ đầu được đánh dấu ở lượt 1, lượt 2 tới cặp lành của bộ sau (không kẹt mãi)."""
    poison = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    healthy = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    async with db_sessionmaker() as db:
        await db.execute(
            update(FloorDocumentRow).where(FloorDocumentRow.floor_pk == poison.floor_pks[0]).values(document={"x": 1})
        )
        await db.commit()
    assert await stack_sets(db_sessionmaker, batch=1) == Counter({"FAILED": 1})
    assert await stack_sets(db_sessionmaker, batch=1) == Counter({"TRUSTED": 1})
    assert list(await _stacking(db_sessionmaker, healthy)) == [healthy.view_ids[1]]


@pytest.mark.parametrize(
    "error", [cv2.error("hỏng"), GEOSException("hỏng"), ZeroDivisionError("hỏng"), ValueError("hỏng")]
)
async def test_stack_sets_marks_any_computation_error_of_a_pair(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Lỗi OpenCV, shapely, chia cho 0, dữ liệu lạ trong phép chồng → mục đánh dấu hỏng mang tên lỗi, lượt vẫn chạy."""

    def broken(*_: object) -> None:
        """Phép chồng giả luôn ném `error`."""
        raise error

    monkeypatch.setattr(stacking, "stack_floors", broken)
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    assert await stack_sets(db_sessionmaker) == Counter({"FAILED": 1})
    marker = FloorStack.model_validate((await _stacking(db_sessionmaker, item))[item.view_ids[1]])
    assert marker.error == type(error).__name__


async def test_stack_sets_marks_an_unknown_error_then_raises_it(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """NO-688: lỗi lạ (`TypeError`) của cặp đầu → mục đánh dấu hỏng rồi lỗi nổi lên; lượt sau đi tiếp cặp lành của bộ
    sau thay vì dừng ở cùng cặp mỗi chu kỳ; cặp hỏng chỉ tính lại khi tài liệu đổi."""

    def broken(*_: object) -> None:
        """Phép chồng giả ném lỗi lạ."""
        raise TypeError("hỏng")

    poison = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    healthy = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    monkeypatch.setattr(stacking, "stack_floors", broken)
    with pytest.raises(TypeError):
        await stack_sets(db_sessionmaker)
    assert "drawing_set_stack_pair_failed" in caplog.text
    marker = FloorStack.model_validate((await _stacking(db_sessionmaker, poison))[poison.view_ids[1]])
    assert (marker.error, marker.shift_mm, marker.revisions) == ("TypeError", None, (1, 1))
    assert await _stacking(db_sessionmaker, healthy) == {}

    monkeypatch.undo()
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})
    assert list(await _stacking(db_sessionmaker, healthy)) == [healthy.view_ids[1]]
    await _bump(db_sessionmaker, poison.floor_pks[1])
    assert await stack_sets(db_sessionmaker) == Counter({"TRUSTED": 1})


async def test_stack_sets_leaves_no_marker_for_a_database_error(
    db_sessionmaker: Maker, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lỗi DB khi đọc tài liệu tầng là lỗi hạ tầng: nổi lên, không để mục hỏng nào (chu kỳ sau thử lại)."""

    async def unavailable(*_: object) -> None:
        """Đọc tài liệu giả: DB không phục vụ."""
        raise OperationalError("SELECT", {}, ConnectionError("mất kết nối"))

    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    monkeypatch.setattr(stacking, "load_documents", unavailable)
    with pytest.raises(OperationalError):
        await stack_sets(db_sessionmaker)
    assert await _stacking(db_sessionmaker, item) == {}


async def test_stack_sets_warns_when_the_set_cap_is_reached(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Trần bộ mỗi lượt: chỉ bộ đầu được xét và có cảnh báo; bộ sau trần chờ (NO-653)."""
    first = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    second = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    assert await stack_sets(db_sessionmaker, set_cap=1) == Counter({"TRUSTED": 1})
    assert "drawing_set_stack_sets_capped" in caplog.text
    assert list(await _stacking(db_sessionmaker, first)) == [first.view_ids[1]]
    assert await _stacking(db_sessionmaker, second) == {}


async def test_stale_uppers_follows_revisions_and_current_views(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """NHA-11b: mục khớp tầng hiện tại thì không cũ; khoá không còn là tầng trên, tầng dưới khác, hay tài liệu một tầng
    đổi `revision` sau lúc tính → cũ (FE không được căn theo nó)."""
    item = await _add_set(db_sessionmaker, fake_clock, _storey(1), _upper(2))
    lower, upper = item.view_ids
    stored = {
        upper: {"lowerRef": lower, "revisions": [1, 1]},
        lower: {"lowerRef": upper, "revisions": [1, 1]},  # tầng dưới cùng không bao giờ là tầng trên
        "dsv_gone": {"lowerRef": lower, "revisions": [1, 1]},
    }
    async with db_sessionmaker() as db:
        assert await stacking.stale_uppers(db, item.set_id, stored) == {lower, "dsv_gone"}
        assert await stacking.stale_uppers(db, item.set_id, {upper: {"lowerRef": "x", "revisions": [1, 1]}}) == {upper}
    await _bump(db_sessionmaker, item.floor_pks[0])
    async with db_sessionmaker() as db:
        assert await stacking.stale_uppers(db, item.set_id, stored) == {upper, lower, "dsv_gone"}
