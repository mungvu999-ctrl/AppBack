"""Mái dựng từ khối đọc trên tờ mặt bằng mái (MAI-01): đọc lúc phân tích, mái chính, mái tầng thấp, và mọi đường lùi về
mái theo đường bao phòng — Postgres thật, bộ `confirmed` dựng bằng helper của `test_set_assembly.py`."""

import logging
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets import analysis
from apps.api.drawing_sets.assembly import assemble_sets, build_roof, frozen_proposal
from apps.api.drawing_sets.lower_roofs import roof_lower_floors
from apps.api.drawing_sets.sheet_roofs import blocks_roof, floor_blocks
from apps.api.drawing_sets.tests.test_set_assembly import (
    RECT,
    _document,
    _Floor,
    _House,
    _house,
    _layer,
    _measured,
    _Plan,
    _room,
    _set_height,
    _spec,
)
from apps.api.drawing_sets.tests.test_set_jobs import put_pages
from apps.api.drawing_sets.tests.test_set_lower_roofs import LOWER, _lower_house
from packages.core.clock import SystemClock
from packages.core.ids import new_id
from packages.db.models.drawing_sets import DrawingSetFileRow, DrawingSetRow
from packages.db.models.spatial import FloorDocumentRow
from packages.domain.drawing_set.building import machine_roof
from packages.domain.drawing_set.set_analysis import PageReading, Text, ViewGuess
from packages.domain.spatial.roof_blocks import RoofBlock, RoofSide
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.drawing_sets import make_set_view
from packages.testing.fixtures.clock import FakeClock
from packages.vision.roofs.tests.roof_drawing import AXES_X, FULL, HEIGHT, WIDTH, gable

Maker = async_sessionmaker[AsyncSession]
LEVEL = "L-0000000001"
ROOF_ID = "RF-42XGK649NKN3ZVXP"
AXES = {"x": [1000.0, 5000.0, 9000.0], "y": [1000.0, 4000.0, 7000.0]}
MAIN = {
    "box": [400.0, 400.0, 9600.0, 7600.0],
    "sides": [[0, 1, 30.0, 3000.0], [0, -1, 30.0, 3000.0]],
    "cap": None,
    "level": True,
}
"""Mái hai dốc trùm quá `RECT` 600 mm; tờ mái đặt lệch mặt bằng 1 m."""


def _sheet(file_id: str, *blocks: dict[str, Any], **more: Any) -> dict[str, Any]:
    """`roofLines.sheet` của tờ mái; mặt bằng cả trang 1000 x 1000 px, 10 mm mỗi px."""
    plan = {
        "fileId": file_id,
        "page": 0,
        "crop": [0.0, 0.0, 1.0, 1.0],
        "size": [1000, 1000],
        "x": [0.0, 0.4, 0.8],
        "y": [0.0, 0.3, 0.6],
    }
    return {"status": "ok", "mmPerPx": 12.7, "fit": 1.0, "axes": AXES, "blocks": list(blocks), "plans": [plan]} | more


async def _add_sheet(maker: Maker, house: _House, *blocks: dict[str, Any], **more: Any) -> None:
    """Thêm hình mái có `roofLines.sheet` vào bộ và đặt tỉ lệ 10 mm/px cho mọi tầng."""
    async with maker() as db:
        file = (
            await db.execute(select(DrawingSetFileRow).where(DrawingSetFileRow.set_id == house.set_id))
        ).scalar_one()
        machine = {"roofLines": {"status": "ok", "sheet": _sheet(file.id, *(blocks or (MAIN,)), **more)}}
        await make_set_view(db, file=file, ord=90, page_index=1, kind="roof", machine=machine)
        for floor in house.floors:
            row = await db.get(FloorDocumentRow, floor.row.pk)
            assert row is not None
            row.scale_mm_per_px, row.scale_source = Decimal(10), "pipeline"
        await db.commit()


def _forms(nodes: Any) -> list[str]:
    """Dạng các mảnh của mái."""
    return [node["roofType"] for node in nodes[1:]]


async def _roof(maker: Maker, floor: _Floor) -> Any:
    """Mái duy nhất của tầng."""
    (roof,) = (await _document(maker, floor)).layer.roofs
    return roof


async def test_assemble_builds_the_roof_read_on_the_roof_sheet(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Tờ mái đọc được: mái đúng khung trên tờ (trùm quá tường 600 mm), không theo đường bao phòng; chạy lại không
    đổi."""
    house = await _house(db_sessionmaker, fake_clock)
    await _add_sheet(db_sessionmaker, house)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    roof = await _roof(db_sessionmaker, house.floors[0])
    assert (roof.source, roof.reviewed, roof.confidence, _forms(roof.nodes)) == ("ai", False, 0.9, ["gable"])
    head, piece = roof.nodes
    assert head["position"] == pytest.approx([4.0, 3.0, 3.0])
    assert piece["pitch"] == 30
    assert piece["width"] + piece["wallThickness"] + 2 * piece["overhang"] * 0.866 == pytest.approx(9.2, abs=0.01)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter()
    assert not caplog.records


async def test_reviewed_form_wins_over_the_sheet(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Người duyệt đã nhập dạng mái: mái theo số của người, không theo tờ mái."""
    chosen = _Plan(form="hip", roof={"form": _measured("hip", "reviewer")})
    house = await _house(db_sessionmaker, fake_clock, chosen)
    await _add_sheet(db_sessionmaker, house)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    assert _forms((await _roof(db_sessionmaker, house.floors[0])).nodes) == ["hip"]
    assert machine_roof(_spec("dwv_1", _Plan())) is True


async def test_roof_follows_the_floor_height_and_the_reviewed_eave(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Đổi chiều cao tầng sau xác nhận → mái đi theo đỉnh tường; cốt diềm người duyệt nhập → cả mái dời tới cốt đó."""
    high = _Plan(roof={"eave_elevation_mm": _measured(3500, "reviewer")})
    house = await _house(db_sessionmaker, fake_clock, _Plan(), high)
    await _add_sheet(db_sessionmaker, house)
    for floor in house.floors:
        await _set_height(db_sessionmaker, floor, 3200)
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 2})
    heights = [(await _roof(db_sessionmaker, floor)).nodes[0]["position"][1] for floor in house.floors]
    assert heights == pytest.approx([3.2, 3.5])


@pytest.mark.parametrize(
    ("more", "warned"),
    [
        ({"status": "noScale"}, False),
        ({"fit": 0.1}, False),
        ({"plans": []}, False),
        ({"blocks": [MAIN | {"box": [1.0]}]}, True),
        ({"blocks": [MAIN | {"sides": [[0, 1, 88.0, 3000.0]]}]}, True),
    ],
    ids=["no-scale", "poor-fit", "no-axes", "malformed", "not-buildable"],
)
async def test_unusable_sheet_falls_back_to_the_outline_roof(
    db_sessionmaker: Maker, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture, more: dict[str, Any], warned: bool
) -> None:
    """Tờ mái không dùng được (kể cả JSONB hỏng, khối ngoài dải Pascal): mái như trước MAI-01, kèm log khi là lỗi."""
    house = await _house(db_sessionmaker, fake_clock)
    await _add_sheet(db_sessionmaker, house, **more)
    with caplog.at_level(logging.WARNING, logger="apps.api.drawing_sets.sheet_roofs"):
        assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    piece = (await _roof(db_sessionmaker, house.floors[0])).nodes[1]
    assert (piece["roofType"], piece["width"], piece["depth"]) == ("gable", 8.2, 6.2)
    assert bool(caplog.records) is warned


async def test_wall_fragments_do_not_block_a_roof_read_on_the_sheet(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Tường vụn làm phòng sai, nhưng khối trên tờ mái không cần phòng; không có tờ mái, hay khối trên tờ không dựng
    được, thì vẫn từ chối như cũ."""
    plan = _Plan(checks=("WALL_FRAGMENTS",))
    house = await _house(db_sessionmaker, fake_clock, plan)
    await _add_sheet(db_sessionmaker, house)
    await _house(db_sessionmaker, fake_clock, plan)
    bad = await _house(db_sessionmaker, fake_clock, plan)
    await _add_sheet(db_sessionmaker, bad, MAIN | {"sides": [[0, 1, 88.0, 3000.0]]})
    assert await assemble_sets(db_sessionmaker, fake_clock) == Counter({"BUILT": 1, "ROOF_SHAPE_COMPLEX": 2})


async def _raise_upper(maker: Maker, house: _House) -> None:
    """Đặt cốt sàn 0 và 3000 cho hai tầng của bản đóng băng."""
    async with maker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        building = dict(row.building)
        proposal = dict(building["confirmed"]["proposal"])
        proposal["levels"] = [
            {
                "levelRef": floor.view_id,
                "elevationMm": _measured(z).model_dump(mode="json", by_alias=True),
                "heightMm": _measured(3000).model_dump(mode="json", by_alias=True),
            }
            for floor, z in zip(house.floors, (0, 3000), strict=True)
        ]
        row.building = {**building, "confirmed": {**building["confirmed"], "proposal": proposal}}
        await db.commit()


@pytest.mark.parametrize("checks", [(), ("OPEN_ENVELOPE",)], ids=["clean", "leaky"])
async def test_lower_roof_takes_form_and_height_from_the_sheet(
    db_sessionmaker: Maker, fake_clock: FakeClock, checks: tuple[str, ...]
) -> None:
    """Mái hiên một dốc ghi trên tờ mái: tầng dưới nhận đúng mái dốc, cốt mép của nó, phần hở còn lại là mái bằng ở đỉnh
    tường; tường bao hở không làm mất mái đọc trên tờ."""
    porch = {"box": [1000.0, 7000.0, 5000.0, 10100.0], "sides": [[0, 1, 15.0, 2500.0]], "cap": None, "level": True}
    house = await _lower_house(db_sessionmaker, fake_clock, LOWER, checks=checks)
    await _raise_upper(db_sessionmaker, house)
    await _add_sheet(db_sessionmaker, house, MAIN | {"sides": [[0, 1, 30.0, 6000.0], [0, -1, 30.0, 6000.0]]}, porch)
    assert await roof_lower_floors(db_sessionmaker, fake_clock) == Counter({"BUILT": 1})
    roof = await _roof(db_sessionmaker, house.floors[0])
    assert _forms(roof.nodes) == ["shed", "flat"]
    head, shed, flat = roof.nodes
    assert head["position"][1] == pytest.approx(2.5)
    assert (shed["pitch"], flat["position"][1]) == (15, pytest.approx(0.5))


async def test_leaky_floor_is_still_refused_when_its_blocks_cannot_be_built(
    db_sessionmaker: Maker, fake_clock: FakeClock
) -> None:
    """Tường bao hở và khối trên tờ mái không dựng được: tầng dưới từ chối như cũ, không dựng theo phòng sai."""
    porch = {"box": [1000.0, 7000.0, 5000.0, 10100.0], "sides": [[0, 1, 88.0, 2500.0]], "cap": None, "level": True}
    house = await _lower_house(db_sessionmaker, fake_clock, LOWER, checks=("OPEN_ENVELOPE",))
    await _raise_upper(db_sessionmaker, house)
    await _add_sheet(db_sessionmaker, house, MAIN | {"sides": [[0, 1, 30.0, 6000.0], [0, -1, 30.0, 6000.0]]}, porch)
    assert "BUILT" not in await roof_lower_floors(db_sessionmaker, fake_clock)
    assert (await _document(db_sessionmaker, house.floors[0])).layer.roofs == ()


def _gable(**more: Any) -> RoofBlock:
    """Khối hai dốc trùm `RECT`."""
    sides = {(0, 1): RoofSide(0.5, 3000.0), (0, -1): RoofSide(0.5, 3000.0)}
    return replace(RoofBlock(-600, -600, 8600, 6600, sides), **more)


@pytest.mark.parametrize("name", ["Lô gia", "Ban công"])
def test_room_names_do_not_change_the_pitched_part(name: str) -> None:
    """PHONG-01 đổi tên phòng "lô gia" thành "ban công" thì mái dốc vẫn phủ phòng ấy: vùng phủ theo khối trên tờ mái."""
    balcony = _room(LEVEL, ((8000, 0), (9200, 0), (9200, 6000), (8000, 6000)), suffix="2", name=name, usage="loggia")
    layer = _layer(LEVEL, _room(LEVEL, RECT), balcony)
    built, hits = build_roof(
        layer,
        _spec("dwv_1", _Plan()),
        None,
        own_id=ROOF_ID,
        level_id=LEVEL,
        height_mm=3000,
        blocks=[_gable(x1_mm=9800)],
    )
    assert not isinstance(built, str)
    assert (_forms(built.nodes), hits) == (["gable"], ())


def test_open_part_beside_the_blocks_is_flat_and_raised_block_covers_nothing() -> None:
    """Phần nhà ngoài khối dốc là mái bằng ở đỉnh tường; dưới khối nổi có tường đỡ vẫn là mái bằng."""

    def forms(block: RoofBlock) -> list[str]:
        """Dạng các mảnh khi nhà là `RECT`."""
        roof = blocks_roof([block], [RECT], thickness_mm=200, own_id=ROOF_ID, level_id=LEVEL, height_mm=3000)
        assert roof is not None
        return _forms(roof.nodes)

    assert forms(_gable(x1_mm=5000)) == ["gable", "flat"]
    assert forms(_gable(wall_mm=1200)) == ["gable", "flat"]
    assert forms(_gable()) == ["gable"]


async def test_floor_without_scale_view_or_roof_gets_no_blocks(db_sessionmaker: Maker, fake_clock: FakeClock) -> None:
    """Tầng chưa hiệu chỉnh tỉ lệ, hình đã mất, hay bản đóng băng không có mái → không khối nào."""
    house = await _house(db_sessionmaker, fake_clock)
    (floor,) = house.floors
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == house.set_id))).scalar_one()
        frozen = frozen_proposal(row.building, row.id)
        assert frozen is not None
        document = await _document(db_sessionmaker, floor)
        assert document.scale_mm_per_px is None
        assert await floor_blocks(db, frozen, floor.view_id, document, 3000) == []
        assert await floor_blocks(db, frozen, "dwv_none", document, 3000) == []
        assert await floor_blocks(db, frozen.model_copy(update={"roofs": ()}), floor.view_id, document, 3000) == []


async def test_analysis_stores_blocks_and_plan_axes(local_storage: LocalDiskStorage) -> None:
    """Hình mái của trang đã đọc chữ: `roofLines.sheet` có khối và lưới trục mặt bằng; trang mặt bằng vắng ảnh thì bỏ;
    trang chưa đọc chữ thì chỉ có nét như cũ."""
    page = gable()
    texts = [Text(text, (x0 * WIDTH, y0 * HEIGHT, x1 * WIDTH, y1 * HEIGHT)) for text, (x0, y0, x1, y1) in page.texts]
    project, set_id, file_id = (new_id(prefix, SystemClock()) for prefix in ("prj", "dws", "dwf"))
    await put_pages(local_storage, project, set_id, file_id, page.png(), page.png())
    guesses = [ViewGuess(0, FULL, "plan", 0.9), ViewGuess(1, FULL, "roof", 0.9), ViewGuess(2, FULL, "plan", 0.9)]
    pages = [(file_id, 0), (file_id, 1), (file_id, 2)]
    readings = [PageReading((WIDTH, HEIGHT), texts=texts)] * 3
    found = await analysis.with_roof_lines(local_storage, guesses, pages, (project, set_id), readings)
    sheet = found[1].machine["roofLines"]["sheet"]
    assert (sheet["status"], len(sheet["blocks"]), len(sheet["plans"])) == ("ok", 1, 1)
    assert sheet["plans"][0]["x"] == pytest.approx([page.px((x, 0))[0] / WIDTH for x in AXES_X], abs=0.0006)
    bare = await analysis.with_roof_lines(local_storage, guesses, pages, (project, set_id))
    assert "sheet" not in bare[1].machine["roofLines"]


async def test_broken_sheet_reading_keeps_the_lines(
    local_storage: LocalDiskStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Đọc khối hỏng → `roofLines` vẫn có nét như cũ, không có `sheet`; không làm hỏng lượt phân tích."""

    def broken(*_args: object) -> None:
        """Thay `roof_sheet`: lỗi của OpenCV/numpy."""
        raise ValueError("rác")

    monkeypatch.setattr(analysis, "roof_sheet", broken)
    page = gable()
    project, set_id, file_id = (new_id(prefix, SystemClock()) for prefix in ("prj", "dws", "dwf"))
    await put_pages(local_storage, project, set_id, file_id, page.png())
    reading = PageReading((WIDTH, HEIGHT), texts=[Text("MẶT BẰNG MÁI", (0, 0, 10, 10))])
    (found,) = await analysis.with_roof_lines(
        local_storage, [ViewGuess(0, FULL, "roof", 0.9)], [(file_id, 0)], (project, set_id), [reading]
    )
    assert found.machine["roofLines"]["status"] in ("ok", "degenerate")
    assert "sheet" not in found.machine["roofLines"]


def test_side_marks_skip_the_roof_plan_on_the_same_page() -> None:
    """Số đối chiếu lấy từ mọi chữ của trang có mặt đứng, mặt cắt (kể cả lề), trừ chữ nằm trong hình mái cùng trang;
    trang mặt bằng và trang chưa đọc thì không có gì."""

    def spot(kind: str, page: int, crop: tuple[float, float, float, float] = FULL) -> analysis.ViewSpot:
        """Một hình của tệp `f`."""
        return analysis.ViewSpot(kind, ("f", page), crop)

    def reading(*texts: tuple[str, float]) -> PageReading:
        """Trang 100 x 100 px, mỗi chữ ở hoành độ cho trước."""
        return PageReading((100, 100), texts=[Text(text, (x - 1, 40, x + 1, 50)) for text, x in texts])

    readings = {
        ("f", 0): reading(("+3.300", 10), ("+3.300", 20)),
        ("f", 1): reading(("+6.900", 5), ("+6.900", 45), ("+9.500", 80), ("+9.500", 90), ("Mái ngói 30°", 30)),
    }
    views = [spot("plan", 0), spot("elevation", 1, (0.1, 0.1, 0.4, 0.8)), spot("roof", 1, (0.6, 0.0, 0.4, 1.0))]
    marks = analysis.side_marks([*views, spot("section", 2)], readings)
    assert (marks.levels, marks.degrees) == ((6900.0,), (30.0,))
