"""Test `low_walls.settle_low_walls` (RAO-01): lan can, tường rào hạ thấp, khung nhà chỉ ôm phần nhà."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest

from apps.worker.pipeline_build.constants import DEFAULT_WALL_HEIGHT_MM
from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.low_walls import FENCE_MM, RAILING_MM, settle_low_walls
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_persist.merge import with_floor_height
from packages.domain.spatial import BoundingBox, Furniture, Opening, Point, Room, Segment, SpatialLayer, Wall
from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.testing.fixtures.clock import FakeClock

_LEVEL = "L-LEVEL00000000001"
_AI: dict[str, Any] = {"confidence": 0.9, "source": "ai", "reviewed": False}
_SCALE = 10.0
"""mm/px của trang giả: tường 220 dày 22 px."""
_PAGE_PX = 1600
_MARGIN = 2000
"""Lề trang (mm): toạ độ test tính từ góc nhà, trang phải trùm cả tường rào nằm ngoài."""

_FLAT = "CĂN HỘ TẦNG 12"
"""Chữ ở lề bản vẽ căn hộ: không cốt sàn."""

XY = tuple[int, int]


def _at(point: XY) -> Point:
    """Điểm mm của test → toạ độ trang (thêm lề)."""
    return Point(x=point[0] + _MARGIN, y=point[1] + _MARGIN)


def _wall(name: str, a: XY, b: XY, *, thick: int = 220, **extra: Any) -> Wall:
    """Tường AI cao mặc định, `envelope` như luật hậu xử lý gán cho đường ngoài cùng."""
    fields: dict[str, Any] = {
        "id": f"W-{name:0>14}",
        "level_id": _LEVEL,
        "centreline": Segment(start=_at(a), end=_at(b)),
        "thickness_mm": thick,
        "detected_thickness_mm": thick,
        "height_mm": DEFAULT_WALL_HEIGHT_MM,
        "kind": "envelope",
        "opening_ids": (),
        **_AI,
    }
    return Wall(**(fields | extra))


def _opening(name: str, wall: str, offset: int, kind: str = "door", height: int = 2100) -> Opening:
    """Ô mở rộng 900 trên tường `wall`."""
    return Opening(
        id=f"D-{name:0>14}",
        wall_id=f"W-{wall:0>14}",
        kind=kind,
        offset_mm=offset,
        width_mm=900,
        height_mm=height,
        sill_height_mm=0,
        swing="left" if kind == "door" else "fixed",
        **_AI,
    )


def _room(name: str, a: XY, b: XY, usage: str = "bedroom", walls: Sequence[str] = ()) -> Room:
    """Phòng chữ nhật từ góc `a` tới góc `b`."""
    corners = ((a[0], a[1]), (b[0], a[1]), (b[0], b[1]), (a[0], b[1]))
    return Room(
        id=f"R-{abs(hash((name, a))) % 10**14:0>14}",
        level_id=_LEVEL,
        name=name,
        usage=usage,
        outline=tuple(_at(corner) for corner in corners),
        area_m2=abs(b[0] - a[0]) * abs(b[1] - a[1]) / 1e6,
        wall_ids=tuple(f"W-{wall:0>14}" for wall in walls),
        **_AI,
    )


def _stair(at: XY) -> Furniture:
    """Thang 1x3 m tâm `at`."""
    return Furniture(
        id="F-00000000000001",
        level_id=_LEVEL,
        kind="stair",
        centre=_at(at),
        bounding_box=BoundingBox(min=_at((at[0] - 500, at[1] - 1500)), max=_at((at[0] + 500, at[1] + 1500))),
        rotation_deg=0,
        **_AI,
    )


def _text(text: str, at: XY) -> TextPx:
    """Chữ có tâm tại `at` (mm)."""
    x, y = (at[0] + _MARGIN) / _SCALE, (at[1] + _MARGIN) / _SCALE
    return TextPx(text=text, box=BoxPx(x_min=x - 20, y_min=y - 5, x_max=x + 20, y_max=y + 5), confidence=0.9)


def _page(hatched: Sequence[Wall], solid: Sequence[Wall] = ()) -> PageRaster:
    """Trang trắng; tường `hatched` gạch chéo (một phần ba điểm mực), `solid` tô đen, còn lại để rỗng."""
    gray = np.full((_PAGE_PX, _PAGE_PX), 255, np.uint8)
    rows, cols = np.indices(gray.shape)
    for wall in (*hatched, *solid):
        half, line = wall.thickness_mm / 2, wall.centreline
        x = sorted((line.start.x, line.end.x))
        y = sorted((line.start.y, line.end.y))
        body = (
            (cols * _SCALE >= x[0] - half)
            & (cols * _SCALE <= x[1] + half)
            & (rows * _SCALE >= y[0] - half)
            & (rows * _SCALE <= y[1] + half)
        )
        gray[body & ((rows + cols) % 3 == 0) if wall in hatched else body] = 0
    return PageRaster(gray=gray, walls=np.zeros(gray.shape, np.bool_))


def _settle(
    layer: SpatialLayer, texts: Sequence[TextPx] = (), page: PageRaster | None = None, *, storey: str = "+3.300"
) -> SpatialLayer:
    """`settle_low_walls` ở tỉ lệ của trang giả; `storey` là chữ ở lề trang (`_FLAT`: bản vẽ căn hộ)."""
    return settle_low_walls(
        layer,
        texts=[*texts, _text(storey, (-1500, -1500))],
        page=page,
        scaling=Scaling(_SCALE, _SCALE),
        clock=FakeClock(start=datetime(2026, 1, 1, tzinfo=UTC)),
    )


def _heights(layer: SpatialLayer) -> Mapping[str, int]:
    """Chiều cao theo tên tường của test (bỏ số 0 đệm); tường mới sinh giữ nguyên id."""
    return {wall.id.removeprefix("W-").lstrip("0"): wall.height_mm for wall in layer.walls}


def _span(wall: Wall) -> tuple[XY, XY]:
    """Hai đầu tim trong toạ độ test."""
    line = wall.centreline
    return (line.start.x - _MARGIN, line.start.y - _MARGIN), (line.end.x - _MARGIN, line.end.y - _MARGIN)


# Nhà 6 x 4 m, phía dưới là một vùng ngoài trời 6 x 3 m; hai tường bên T và P chạy suốt 7 m.
_HOUSE = (
    _wall("TREN", (0, 0), (6000, 0)),
    _wall("GIUA", (0, 4000), (6000, 4000)),
    _wall("TRAI", (0, 0), (0, 7000)),
    _wall("PHAI", (6000, 0), (6000, 7000)),
    _wall("DUOI", (0, 7000), (6000, 7000)),
)
_INSIDE = _room("phòng ngủ", (110, 110), (5890, 3890), walls=("TREN", "GIUA", "TRAI", "PHAI"))
_YARD = ((110, 4110), (5890, 6890))


def _yard(name: str, usage: str = "other") -> Room:
    """Vùng ngoài trời dưới nhà, tên và công năng tuỳ ý."""
    return _room(name, *_YARD, usage=usage, walls=("GIUA", "TRAI", "PHAI", "DUOI"))


def _layer(yard: Room, walls: Sequence[Wall] = _HOUSE, openings: Sequence[Opening] = ()) -> SpatialLayer:
    """Lớp nhà + vùng ngoài trời."""
    return SpatialLayer(walls=tuple(walls), openings=tuple(openings), rooms=(_INSIDE, yard), furniture=())


@pytest.mark.parametrize("name", ["sân thượng", "sân trời"])
def test_terrace_parapet_is_low_and_the_side_walls_are_cut_where_the_house_ends(name: str) -> None:
    """Sân thượng, sân trời: tường ngoài cùng thành lan can; tường bên nửa nhà nửa lan can cắt đúng tim tường giữa."""
    built = _settle(_layer(_yard(name)))
    low = [wall for wall in built.walls if wall.height_mm == RAILING_MM]
    assert sorted(_span(wall) for wall in low) == [
        ((0, 4000), (0, 7000)),
        ((0, 7000), (6000, 7000)),
        ((6000, 4000), (6000, 7000)),
    ]
    assert {wall.kind for wall in low} == {"partition"}
    tall = [wall for wall in built.walls if wall.height_mm == DEFAULT_WALL_HEIGHT_MM]
    assert {wall.kind for wall in tall} == {"envelope"}
    assert max(point[1] for wall in tall for point in _span(wall)) == 4000


def test_room_wall_ids_follow_the_pieces_they_touch() -> None:
    """Phòng ngủ giữ nửa tường nhà, sân giữ nửa lan can; khúc dài nhất giữ id cũ nên ghi chú, kích thước không gãy."""
    built = _settle(_layer(_yard("sân thượng")))
    height = {wall.id: wall.height_mm for wall in built.walls}
    bedroom, yard = built.rooms
    assert {height[wall_id] for wall_id in bedroom.wall_ids} == {DEFAULT_WALL_HEIGHT_MM}
    assert sorted(height[wall_id] for wall_id in yard.wall_ids) == [RAILING_MM] * 3 + [DEFAULT_WALL_HEIGHT_MM]
    assert _HOUSE[2].id in bedroom.wall_ids


def test_partition_between_house_and_terrace_becomes_envelope() -> None:
    """Tường giữa nhà và sân thượng nằm trong khung cũ nên là `partition`; nhà thật dừng ở đó → `envelope`."""
    walls = [wall.model_copy(update={"kind": "partition"}) if wall is _HOUSE[1] else wall for wall in _HOUSE]
    middle = next(wall for wall in _settle(_layer(_yard("sân phơi"), walls)).walls if wall.id == _HOUSE[1].id)
    assert (middle.kind, middle.height_mm) == ("envelope", DEFAULT_WALL_HEIGHT_MM)


@pytest.mark.parametrize("name", ["giặt - phơi", "gara", "phòng khách"])
def test_indoor_rooms_keep_full_height_walls(name: str) -> None:
    """Giặt phơi, nhà xe dù máy đặt công năng lô gia, và mọi phòng có tên trong nhà: lớp không đổi."""
    layer = _layer(_yard(name, usage="loggia" if name != "phòng khách" else "livingRoom"))
    assert _settle(layer) == layer


def test_unnamed_or_porch_space_with_house_like_walls_stays_tall() -> None:
    """Lô gia có má bên vẽ y tường nhà, và vùng không tên: chỉ có chữ thì chưa đủ để hạ."""
    page = _page(_HOUSE)
    for yard in (_yard("lô gia", "loggia"), _yard("phòng chưa rõ tên")):
        assert set(_heights(_settle(_layer(yard), page=page)).values()) == {DEFAULT_WALL_HEIGHT_MM}
    named = _settle(_layer(_yard("lô gia", "loggia")), [_text("BAN CÔNG", (3000, 5500))], page)
    assert set(_heights(named).values()) == {DEFAULT_WALL_HEIGHT_MM}


@pytest.mark.parametrize("solid", [False, True])
def test_balcony_railing_is_told_from_house_wall_by_its_ink(solid: bool) -> None:
    """Ban công cùng bề dày tường nhà: ruột rỗng hay tô đen, khác gạch chéo của nhà → lan can."""
    page = _page(_HOUSE[:4], _HOUSE[4:] if solid else ())
    if not solid:
        page.gray[int((7000 + _MARGIN - 110) / _SCALE) :] = 255
    built = _settle(_layer(_yard("lô gia", "loggia")), [_text("BAN CÔNG", (3000, 5500))], page)
    assert _heights(built)["DUOI"] == RAILING_MM
    assert _heights(built)["TREN"] == DEFAULT_WALL_HEIGHT_MM


def test_ink_tells_nothing_when_the_house_walls_are_drawn_hollow() -> None:
    """Bản vẽ tường hai nét rỗng (căn hộ thật ch-03, f-11): mực vài phần trăm không phải chứng cứ, không hạ gì."""
    page = _page(())
    page.gray[::12] = 0
    for yard in (_yard("lô gia", "loggia"), _yard("phòng chưa rõ tên")):
        assert set(_heights(_settle(_layer(yard), page=page)).values()) == {DEFAULT_WALL_HEIGHT_MM}


def test_bedroom_with_a_leaky_outline_is_not_a_yard() -> None:
    """Phòng ngủ hở hơn một phần tư chu vi (ch-04) là máy khép sót, không phải sân như "LỐI ĐI"."""
    walls = (*_HOUSE[:2], _wall("TRAI", (0, 0), (0, 4000)), _wall("PHAI", (6000, 0), (6000, 4000)))
    glass = _wall("KINH", (6000, 4000), (6000, 7000), thick=60)
    heights = _heights(_settle(_layer(_yard("phòng ngủ con gái", "bedroom"), (*walls, glass))))
    assert heights["KINH"] == DEFAULT_WALL_HEIGHT_MM


def test_wall_far_from_every_room_needs_an_outdoor_word_on_the_page() -> None:
    """Không giáp phòng nào: chữ "SÂN VƯỜN" cho biết đó là rào; không chữ nào thì là phòng máy bỏ sót (ch-09, f-14)."""
    fence = _wall("RAO", (9000, 0), (9000, 6000), thick=110)
    layer = SpatialLayer(walls=(*_HOUSE[:2], fence), openings=(), rooms=(_INSIDE,), furniture=())
    assert _heights(_settle(layer))["RAO"] == DEFAULT_WALL_HEIGHT_MM
    assert _heights(_settle(layer, [_text("SÂN VƯỜN", (8000, 3000))]))["RAO"] == RAILING_MM


def test_door_in_a_balcony_wall_means_it_is_a_house_wall() -> None:
    """Lan can trên cao không có cửa: tường 110 quanh ban công có cửa đi thì giữ cao; ở tầng ±0.000 thì là cổng."""
    walls = (*_HOUSE[:4], _wall("DUOI", (0, 7000), (6000, 7000), thick=110))
    layer = _layer(_yard("lô gia", "loggia"), walls, [_opening("CUA", "DUOI", 2000)])
    named = _text("BAN CÔNG", (3000, 5500))
    assert _heights(_settle(layer, [named]))["DUOI"] == DEFAULT_WALL_HEIGHT_MM
    assert _heights(_settle(layer, [named, _text("+-0.000", (3000, 2000))]))["DUOI"] == RAILING_MM


def test_unnamed_space_ringed_by_hollow_walls_is_promoted_to_a_yard() -> None:
    """Vùng không tên: quá nửa mặt ngoài là nét lan can thì cả vùng là sân, tường bên mỏng cũng hạ theo."""
    walls = [
        *_HOUSE[:2],
        _wall("TRAI", (0, 0), (0, 4000)),
        _wall("PHAI", (6000, 0), (6000, 4000)),
        _wall("DUOI", (0, 7000), (6000, 7000)),
        _wall("BENT", (0, 4000), (0, 7000), thick=150),
        _wall("BENP", (6000, 4000), (6000, 7000), thick=60),
    ]
    built = _settle(_layer(_yard("phòng chưa rõ tên"), walls), page=_page([*walls[:4], walls[5]]))
    assert _heights(built) == dict.fromkeys(("TREN", "GIUA", "TRAI", "PHAI"), DEFAULT_WALL_HEIGHT_MM) | dict.fromkeys(
        ("DUOI", "BENT", "BENP"), RAILING_MM
    )


def test_window_keeps_a_covered_drying_yard_wall_tall_and_the_note_lowers_only_its_wall() -> None:
    """Sân phơi có mái che (anh26 T3): tường có cửa sổ là tường nhà; ghi chú "TƯỜNG LAN CAN H = 1,1 m" chỉ tường nó."""
    window = _opening("CUASO", "PHAI", 5000, "window")
    texts = [_text("SÂN PHƠI (CÓ MÁI CHE)", (3000, 5000)), _text("TƯỜNG LAN CAN H = 1,2 m", (3000, 6500))]
    built = _settle(_layer(_yard("phòng chưa rõ tên"), openings=[window]), texts, _page(_HOUSE))
    assert _heights(built) == dict.fromkeys(("TREN", "GIUA", "TRAI", "PHAI"), DEFAULT_WALL_HEIGHT_MM) | {"DUOI": 1200}
    assert built.openings == (window,)


@pytest.mark.parametrize(
    ("note", "height"),
    [
        ("LAN CAN GẠCH BÔNG GIÓ CAO 1200", 1200),
        ("VÁCH KÍNH H=900mm", 900),
        ("LAN CAN H=100", RAILING_MM),
        ("CỬA H=2100", RAILING_MM),
    ],
)
def test_written_height_is_used_when_it_is_believable(note: str, height: int) -> None:
    """Chữ ghi chiều cao tường thấp thắng mặc định; số ngoài khoảng tin được hay chữ của thứ khác thì bỏ."""
    built = _settle(_layer(_yard("sân thượng")), [_text(note, (3000, 5500))])
    assert _heights(built)["DUOI"] == height


def test_only_a_note_that_says_glass_paints_the_wall_as_glass() -> None:
    """Chữ "VÁCH KÍNH H=1200" → hai mặt kính để web vẽ vách kính; "LAN CAN" không nói kính thì để tường đặc."""
    for note, glass in (("VÁCH KÍNH H=1200 + CỔNG", True), ("LAN CAN CAO 1200", False)):
        built = _settle(_layer(_yard("sân thượng")), [_text(note, (3000, 5500))])
        paints = {wall.height_mm: wall.paint for wall in built.walls}
        assert paints[DEFAULT_WALL_HEIGHT_MM] is None
        paint = paints[1200]
        assert (paint is not None and paint.interior == paint.exterior == "library:preset-glass") is glass


def test_ground_fence_with_gate_is_split_from_the_house_and_the_gate_is_clamped() -> None:
    """Tường nhà kéo dài thành rào có cổng (can08 T1): tách ở góc nhà, cổng giữ lại và không cao hơn rào."""
    walls = (*_HOUSE[:2], _wall("TRAI", (0, 0), (0, 4000)), _wall("PHAI", (6000, 0), (6000, 9000)))
    gate = _opening("CONG", "PHAI", 6000)
    layer = SpatialLayer(walls=walls, openings=(gate,), rooms=(_INSIDE,), furniture=())
    built = _settle(layer, [_text("+-0.000", (3000, 2000))], _page([*walls[:3], _wall("X", (6000, 0), (6000, 4000))]))
    fence = next(wall for wall in built.walls if wall.height_mm == FENCE_MM)
    assert (_span(fence), fence.id) == (((6000, 4000), (6000, 9000)), walls[3].id)
    (moved,) = built.openings
    assert (moved.wall_id, moved.offset_mm, moved.height_mm) == (fence.id, 2000, FENCE_MM)
    assert fence.opening_ids == (moved.id,)


def test_false_window_on_a_hollow_parapet_is_dropped_and_a_cut_never_lands_inside_an_opening() -> None:
    """Hộp cửa sổ trên lan can rỗng là đọc nhầm nét (anh27 T4) → bỏ; ô mở trùm chỗ cắt thì cắt ở mép ô."""
    fake, door = _opening("GIA", "DUOI", 2000, "window"), _opening("CUA", "TRAI", 3300)
    built = _settle(_layer(_yard("sân thượng"), openings=[fake, door]), page=_page(_HOUSE[:2]))
    assert [item.id for item in built.openings] == [door.id]
    assert next(wall for wall in built.walls if wall.id.endswith("DUOI")).opening_ids == ()
    left = sorted(_span(wall) for wall in built.walls if _span(wall)[0][0] == _span(wall)[1][0] == 0)
    assert left == [((0, 0), (0, 4200)), ((0, 4200), (0, 7000))]


def test_curved_wall_is_never_cut_and_follows_its_longer_part() -> None:
    """Tường cong không cắt (hai nửa cung không còn đúng độ cong); lan can cong vẫn hạ."""
    walls = [wall.model_copy(update={"curve_offset_mm": 400}) if wall is _HOUSE[4] else wall for wall in _HOUSE]
    walls[3] = walls[3].model_copy(update={"curve_offset_mm": 60})
    built = _settle(_layer(_yard("sân thượng"), walls))
    assert _heights(built)["DUOI"] == RAILING_MM
    assert _heights(built)["PHAI"] == DEFAULT_WALL_HEIGHT_MM
    assert sum(_span(wall)[0][0] == 6000 for wall in built.walls) == 1


def test_loose_thin_line_outside_is_removed_unless_a_note_names_it() -> None:
    """Mép hồ bơi (anh07 T1): nét 50 mm đứng riêng ngoài trời không phải tường; ghi "VÁCH KÍNH H=1200" thì là vách."""
    line = _wall("HOBOI", (9000, 1000), (9000, 6000), thick=50)
    layer = _layer(_yard("sân thượng"), (*_HOUSE, line))
    assert "HOBOI" not in _heights(_settle(layer))
    assert _heights(_settle(layer, [_text("VÁCH KÍNH H=1200", (9500, 3000))]))["HOBOI"] == 1200


def test_wall_around_a_space_the_rooms_missed_stays_tall() -> None:
    """Chỗ trống bị tường vây kín là phòng chưa khép, không phải sân: tường quanh nó giữ nguyên dù ruột rỗng."""
    walls = (*_HOUSE[:2], _wall("TRAI", (0, 0), (0, 9000)), _wall("PHAI", (6000, 0), (6000, 9000)))
    below = _wall("DUOI", (0, 9000), (6000, 9000))
    layer = SpatialLayer(walls=(*walls, below), openings=(), rooms=(_INSIDE,), furniture=())
    assert set(_heights(_settle(layer, page=_page(walls))).values()) == {DEFAULT_WALL_HEIGHT_MM}


def test_rooflight_curb_on_the_terrace_is_low() -> None:
    """Gờ "MÁI KÍNH" máy khép thành phòng rồi đặt tên (anh02 T3): giáp sân thượng nên là gờ thấp, không phải buồng."""
    curb = (_wall("GOT", (2000, 4000), (2000, 5500), thick=100), _wall("GOP", (3500, 4000), (3500, 5500), thick=100))
    top = _wall("GOD", (2000, 5500), (3500, 5500), thick=100)
    layer = _layer(_yard("sân thượng"), (*_HOUSE, *curb, top))
    layer = layer.model_copy(update={"rooms": (*layer.rooms, _room("buồng thang", (2050, 4110), (3450, 5450)))})
    heights = _heights(_settle(layer, [_text("MÁI KÍNH", (2750, 4800))]))
    assert {heights[name] for name in ("GOT", "GOP", "GOD")} == {RAILING_MM}


def test_named_space_open_to_the_yard_counts_as_a_porch() -> None:
    """Vùng "LỐI ĐI" hở hơn một phần tư chu vi (anh07 T1) là sân, dù tên giống phòng; tường kính bên cạnh là vách."""
    walls = (*_HOUSE[:2], _wall("TRAI", (0, 0), (0, 4000)), _wall("PHAI", (6000, 0), (6000, 4000)))
    glass = _wall("KINH", (6000, 4000), (6000, 7000), thick=60)
    heights = _heights(_settle(_layer(_yard("lối đi", "corridor"), (*walls, glass))))
    assert (heights["KINH"], heights["PHAI"]) == (RAILING_MM, DEFAULT_WALL_HEIGHT_MM)


def test_wall_shared_by_two_loggias_stays_tall() -> None:
    """Vách ngăn hai lô gia xây cao hết tầng: rỗng ruột nhưng dày như tường nhà thì không hạ."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000))
    texts = [_text("BAN CÔNG", (1500, 5500)), _text("LÔ GIA", (4500, 5500))]
    rooms = (
        _INSIDE,
        _room("lô gia", (110, 4110), (2890, 6890), "loggia"),
        _room("lô gia 2", (3110, 4110), (5890, 6890), "loggia"),
    )
    layer = SpatialLayer(walls=(*_HOUSE, split), openings=(), rooms=rooms, furniture=())
    assert _heights(_settle(layer, texts, _page(_HOUSE)))["NGAN"] == DEFAULT_WALL_HEIGHT_MM


def test_nothing_to_compare_leaves_the_layer_alone() -> None:
    """Không phòng, không tường, hay không tường nào là mặt ngoài nhà: không biết đâu là nhà thì không hạ gì."""
    no_rooms = SpatialLayer(walls=_HOUSE, openings=(), rooms=(), furniture=())
    no_walls = SpatialLayer(walls=(), openings=(), rooms=(_INSIDE,), furniture=())
    only_yard = SpatialLayer(walls=_HOUSE, openings=(), rooms=(_yard("sân thượng"),), furniture=())
    assert _settle(no_rooms) is no_rooms
    assert _settle(no_walls) is no_walls
    assert _settle(only_yard) == only_yard


def test_dangling_wall_id_on_a_room_is_left_for_the_integrity_check() -> None:
    """Phòng trỏ tường không có trong lớp: bước này không vỡ, `check_integrity` phía sau mới báo."""
    built = _settle(_layer(_yard("sân thượng").model_copy(update={"wall_ids": ("W-00000000KHONGCO",)})))
    assert built.rooms[1].wall_ids == ("W-00000000KHONGCO",)


def test_floor_height_raises_house_walls_but_not_the_parapet() -> None:
    """Bước ghi đặt chiều cao tầng cho tường nhà; lan can giữ chiều cao thấp."""
    stored = with_floor_height(_settle(_layer(_yard("sân thượng"))), 3300)
    assert {wall.height_mm for wall in stored.walls} == {3300, RAILING_MM}


@pytest.mark.parametrize(
    ("storey", "word", "height"),
    [
        (_FLAT, "sân phơi", DEFAULT_WALL_HEIGHT_MM),
        ("+45.600", "sân phơi", DEFAULT_WALL_HEIGHT_MM),
        ("+6.900", "sân phơi", RAILING_MM),
        ("MÁI TUM", "sân phơi", RAILING_MM),
        (_FLAT, "sân thượng", RAILING_MM),
    ],
)
def test_drying_yard_is_open_to_the_sky_only_in_a_house(storey: str, word: str, height: int) -> None:
    """Sân phơi căn hộ là lô gia xây kín; có cốt sàn tầng trên hay tum mới là sân phơi trên mái."""
    built = _settle(_layer(_yard(word)), [_text(word, (3000, 5500))], storey=storey)
    assert _heights(built)["DUOI"] == height


@pytest.mark.parametrize(
    ("thick", "solid", "opening", "low"),
    [
        (220, False, None, False),  # tường tô nhạt, dày như tường nhà (cn-06)
        (100, True, None, False),  # mảnh nhưng cùng nét tường nhà
        (100, False, "window", False),  # mặt lô gia lắp kính
        (100, False, None, True),
    ],
)
def test_apartment_loggia_front_is_low_only_when_thin_and_drawn_unlike_a_wall(
    thick: int, solid: bool, opening: str | None, low: bool
) -> None:
    """Căn hộ: một chứng cứ không đủ; cửa sổ trên mặt lô gia giữ nguyên cùng tường."""
    front = _wall("DUOI", (0, 7000), (6000, 7000), thick=thick, opening_ids=(f"D-{1:0>14}",) if opening else ())
    walls = (*_HOUSE[:4], front)
    openings = [_opening("1", "DUOI", 2500, opening)] if opening else []
    page = _page((*walls[:4], *((front,) if solid else ())))
    built = _settle(_layer(_yard("lô gia", "loggia"), walls, openings), page=page, storey=_FLAT)
    assert _heights(built)["DUOI"] == (RAILING_MM if low else DEFAULT_WALL_HEIGHT_MM)
    assert len(built.openings) == len(openings)


def _balcony(
    strokes: Sequence[int], opening: str | None = None, *, solid_to: int = 0, beyond: Sequence[Wall] = ()
) -> SpatialLayer:
    """Căn hộ tường tô đặc có ban công; cạnh ngoài dày 220 vẽ bằng các nét dọc 20 mm cách tim `strokes` mm.

    `solid_to`: cạnh ngoài tô đặc từ x = 0 tới đó; `beyond`: tường nằm ngoài ban công."""
    front = _wall("DUOI", (0, 7000), (6000, 7000), opening_ids=(f"D-{1:0>14}",) if opening else ())
    lines = [_wall("NET", (0, 7000 + at), (6000, 7000 + at), thick=20) for at in strokes]
    body = [_wall("DAC", (0, 7000), (solid_to, 7000))] if solid_to else []
    page = _page((), (*_HOUSE[:4], *lines, *body, *beyond))
    openings = [_opening("1", "DUOI", 2500, opening)] if opening else []
    layer = _layer(_yard("ban công", "loggia"), (*_HOUSE[:4], front, *beyond), openings)
    return _settle(layer, [_text("BAN CÔNG", (3000, 5500))], page, storey=_FLAT)


_RAIL = (-100, 100)


@pytest.mark.parametrize(
    ("strokes", "opening", "low"),
    [
        pytest.param(_RAIL, None, True, id="hai-net"),
        pytest.param(_RAIL, "window", True, id="doc-nham-cua-so"),
        pytest.param(_RAIL, "door", True, id="doc-nham-cua-di"),
        pytest.param((100,), None, True, id="cham-mot-net"),
        pytest.param((-100, -40, 40, 100), "window", False, id="kinh-bon-net"),
        pytest.param(range(-100, 101, 10), None, False, id="tuong-dac"),
        pytest.param(range(20, 171, 10), None, False, id="mep-tuong-dac"),
    ],
)
def test_two_empty_lines_around_a_named_balcony_are_a_railing(
    strokes: Sequence[int], opening: str | None, low: bool
) -> None:
    """Lan can dày như tường nhà vẫn thấp khi chỉ là hai nét; cửa máy đọc nhầm trên nó bị bỏ, cửa kính thật thì giữ."""
    built = _balcony(strokes, opening)
    assert _heights(built)["DUOI"] == (RAILING_MM if low else DEFAULT_WALL_HEIGHT_MM)
    assert len(built.openings) == (0 if low or opening is None else 1)


def test_solid_part_of_a_balcony_edge_stays_tall() -> None:
    """Nửa đầu cạnh ngoài tô đặc là tường, nửa sau hai nét là lan can: cắt ở chỗ đổi nét."""
    built = _balcony(_RAIL, solid_to=3000)
    edge = sorted(
        (_span(wall), wall.height_mm) for wall in built.walls if _span(wall)[0][1] == _span(wall)[1][1] == 7000
    )
    assert [height for _, height in edge] == [DEFAULT_WALL_HEIGHT_MM, RAILING_MM]
    assert edge[0][0][1][0] == pytest.approx(3000, abs=200)


@pytest.mark.parametrize(("opening", "kept"), [("door", 1), ("window", 0)])
def test_door_with_house_walls_beyond_is_not_on_a_railing(opening: str, kept: int) -> None:
    """Cửa lùa thật cũng hai nét: sau nó còn tường của phòng chưa khép được (tt073, tt094) thì giữ cả tường lẫn cửa."""
    built = _balcony(_RAIL, opening, beyond=[_wall("XA", (0, 11000), (6000, 11000))])
    assert len(built.openings) == kept
    hosts = {item.wall_id for item in built.openings}
    assert all(wall.height_mm == DEFAULT_WALL_HEIGHT_MM for wall in built.walls if wall.id in hosts)


def test_balcony_edge_facing_a_closed_pocket_stays_tall() -> None:
    """Bên kia cạnh ban công là khoảng bị tường vây kín mà chưa thành phòng: không phải ngoài trời, giữ cao."""
    pocket = [
        _wall("XT", (0, 7000), (0, 11500)),
        _wall("XP", (6000, 7000), (6000, 11500)),
        _wall("XD", (0, 11500), (6000, 11500)),
    ]
    assert _heights(_balcony(_RAIL, beyond=pocket))["DUOI"] == DEFAULT_WALL_HEIGHT_MM


def test_two_lines_prove_nothing_when_house_walls_are_hollow_too() -> None:
    """Tường nhà cũng vẽ rỗng: hai nét quanh ban công có thể là tường, giữ cao."""
    page = _page((), [_wall("NET", (0, 7000 + at), (6000, 7000 + at), thick=20) for at in _RAIL])
    built = _settle(_layer(_yard("ban công", "loggia")), [_text("BAN CÔNG", (3000, 5500))], page, storey=_FLAT)
    assert _heights(built)["DUOI"] == DEFAULT_WALL_HEIGHT_MM


def test_apartment_scraps_in_a_shaft_and_unnamed_rooms_stay_tall() -> None:
    """Căn hộ: mảnh mỏng không giáp phòng nào (hộp kỹ thuật) và tường quanh phòng chưa rõ tên không là lan can."""
    scrap = _wall("MANH", (6500, 1000), (7200, 1000), thick=60)
    front = _wall("DUOI", (0, 7000), (6000, 7000), thick=60)
    built = _settle(
        _layer(_yard("phòng chưa rõ tên"), (*_HOUSE[:4], front, scrap)), [_text("LÔ GIA", (9000, 9000))], storey=_FLAT
    )
    assert set(_heights(built).values()) == {DEFAULT_WALL_HEIGHT_MM}


@pytest.mark.parametrize(
    ("usage", "thick", "opened", "height"),
    [
        ("corridor", 110, False, RAILING_MM),
        ("livingRoom", 110, False, RAILING_MM),
        ("bedroom", 110, False, DEFAULT_WALL_HEIGHT_MM),
        ("corridor", 180, False, DEFAULT_WALL_HEIGHT_MM),
        ("corridor", 110, True, DEFAULT_WALL_HEIGHT_MM),
    ],
)
def test_thin_wall_between_a_void_and_a_gallery_is_a_railing(usage: str, thick: int, opened: bool, height: int) -> None:
    """Ô thông tầng cạnh lối đi (anh02): tường mảnh không cửa là lan can; vách phòng ngủ, vách dày, có cửa giữ cao."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000), thick=thick)
    rooms = (
        _INSIDE,
        _room("phòng chưa rõ tên", (110, 4110), (2890, 6890), "other"),
        _room("phòng bên", (3110, 4110), (5890, 6890), usage),
    )
    openings = (_opening("CUA", "NGAN", 1000),) if opened else ()
    layer = SpatialLayer(walls=(*_HOUSE, split), openings=openings, rooms=rooms, furniture=())
    heights = _heights(_settle(layer, [_text("THÔNG TẦNG", (1500, 5500))], _page((*_HOUSE, split))))
    assert heights == {name: DEFAULT_WALL_HEIGHT_MM for name in heights} | {"NGAN": height}


def test_loose_balcony_rail_is_kept_when_the_balcony_is_named_beside_it() -> None:
    """Lan can 60 mm vẽ rời hai đầu (anh12): có chữ BAN CÔNG cạnh nó thì giữ và hạ thấp, không có thì là nét lạc."""
    rail = _wall("CAN", (8000, 500), (8000, 4500), thick=60)
    layer = _layer(_yard("phòng khách", usage="livingRoom"), (*_HOUSE, rail))
    page = _page(_HOUSE)
    assert _heights(_settle(layer, [_text("BAN CÔNG", (7000, 2500))], page))["CAN"] == RAILING_MM
    assert "CAN" not in _heights(_settle(layer, [], page))


def _pen_page(pens: Mapping[Wall, int]) -> PageRaster:
    """Trang chỉ vẽ nét bao: mỗi tường hai mặt, bề dày nét (px) theo `pens`; ruột rỗng nên mực trong thân bằng 0."""
    gray = np.full((_PAGE_PX, _PAGE_PX), 255, np.uint8)
    for wall, pen in pens.items():
        half, line = wall.thickness_mm / 2, wall.centreline
        x, y = sorted((line.start.x, line.end.x)), sorted((line.start.y, line.end.y))
        for side in (-1, 1):
            if y[0] == y[1]:
                row, run = round((y[0] + side * half) / _SCALE), slice(round(x[0] / _SCALE), round(x[1] / _SCALE))
                gray[slice(row, row + pen) if side < 0 else slice(row - pen + 1, row + 1), run] = 0
            else:
                col, run = round((x[0] + side * half) / _SCALE), slice(round(y[0] / _SCALE), round(y[1] / _SCALE))
                gray[run, slice(col, col + pen) if side < 0 else slice(col - pen + 1, col + 1)] = 0
    return PageRaster(gray=gray, walls=np.zeros(gray.shape, np.bool_))


# Như `_HOUSE` nhưng hai tường bên hết ở chỗ hết nhà, sân có tường bên riêng.
_PARTED = (
    *_HOUSE[:2],
    _wall("TRAI", (0, 0), (0, 4000)),
    _wall("PHAI", (6000, 0), (6000, 4000)),
    _wall("DUOI", (0, 7000), (6000, 7000)),
    _wall("BENT", (0, 4000), (0, 7000)),
    _wall("BENP", (6000, 4000), (6000, 7000)),
)


def test_fine_pen_makes_a_balcony_railing_and_heavy_pen_keeps_a_wall_tall() -> None:
    """Cùng bề dày 220: nét bao mảnh là lan can, nét bao đậm như tường nhà thì không hạ, kể cả quanh sân thượng."""
    pens = dict.fromkeys(_PARTED, 6) | {_PARTED[4]: 4}
    porch = _settle(_layer(_yard("lô gia", "loggia"), _PARTED), [_text("BAN CÔNG", (3000, 5500))], _pen_page(pens))
    roof = _settle(_layer(_yard("sân thượng"), _PARTED), page=_pen_page(pens))
    for built in (porch, roof):
        heights = _heights(built)
        assert heights == {name: DEFAULT_WALL_HEIGHT_MM for name in heights} | {"DUOI": RAILING_MM}


def test_fine_pen_does_not_lower_a_full_wall_with_a_window() -> None:
    """Tường dày như tường nhà mà có cửa sổ: nét mảnh một mình không đủ để hạ."""
    window = _opening("CUASO", "DUOI", 2500, "window")
    page = _pen_page(dict.fromkeys(_PARTED, 6) | {_PARTED[4]: 4})
    built = _settle(_layer(_yard("lô gia", "loggia"), _PARTED, [window]), [_text("BAN CÔNG", (3000, 5500))], page)
    assert _heights(built)["DUOI"] == DEFAULT_WALL_HEIGHT_MM


@pytest.mark.parametrize(("pen", "height"), [(4, RAILING_MM), (6, DEFAULT_WALL_HEIGHT_MM)])
def test_light_well_needs_the_fine_pen_to_have_a_railing(pen: int, height: int) -> None:
    """Quanh giếng trời vách xây cao nhiều hơn lan can: tường mảnh phải vẽ nét mảnh mới hạ (can07)."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000), thick=110)
    rooms = (
        _INSIDE,
        _room("giếng trời", (110, 4110), (2890, 6890), "other"),
        _room("hành lang", (3110, 4110), (5890, 6890), "corridor"),
    )
    layer = SpatialLayer(walls=(*_HOUSE, split), openings=(), rooms=rooms, furniture=())
    assert _heights(_settle(layer, page=_pen_page(dict.fromkeys(_HOUSE, 6) | {split: pen})))["NGAN"] == height


def _split_flat(
    *,
    pen: int | None,
    name: str = "phòng khách",
    usage: str = "livingRoom",
    said: str = "THÔNG TẦNG",
    stair: bool = False,
) -> SpatialLayer:
    """Vách 110 giữa phòng `name` (có chữ `said`) và lối đi; `pen`: cỡ nét bao của vách (`None`: cả nhà tô đặc)."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000), thick=110)
    rooms = (
        _INSIDE,
        _room(name, (110, 4110), (2890, 6890), usage),
        _room("hành lang", (3110, 4110), (5890, 6890), "corridor"),
    )
    things = (_stair((1500, 5500)),) if stair else ()
    layer = SpatialLayer(walls=(*_HOUSE, split), openings=(), rooms=rooms, furniture=things)
    page = _page((), (*_HOUSE, split)) if pen is None else _pen_page(dict.fromkeys(_HOUSE, 6) | {split: pen})
    return _settle(layer, [_text(said, (1500, 6200))], page)


def test_solid_partition_beside_a_corridor_stays_tall() -> None:
    """Căn hộ tường tô đặc (syn-can-ho-150): vách 110 giữa phòng khách và lối đi không phải lan can."""
    assert _heights(_split_flat(pen=None))["NGAN"] == DEFAULT_WALL_HEIGHT_MM


@pytest.mark.parametrize(("pen", "height"), [(4, RAILING_MM), (6, DEFAULT_WALL_HEIGHT_MM)])
def test_room_that_only_mentions_a_void_needs_the_fine_pen(pen: int, height: int) -> None:
    """Phòng khách có ghi chú THÔNG TẦNG không phải ô thông tầng: vách nét đậm giữ cao, nét lan can mới hạ."""
    assert _heights(_split_flat(pen=pen))["NGAN"] == height


def test_heavy_pen_beside_a_real_void_stays_tall() -> None:
    """Ngay cạnh ô thông tầng thật, vách vẽ nét đậm như tường nhà vẫn là tường."""
    assert _heights(_split_flat(pen=6, name="thông tầng", usage="other"))["NGAN"] == DEFAULT_WALL_HEIGHT_MM
    assert _heights(_split_flat(pen=4, name="thông tầng", usage="other"))["NGAN"] == RAILING_MM


@pytest.mark.parametrize(("stair", "height"), [(True, RAILING_MM), (False, DEFAULT_WALL_HEIGHT_MM)])
def test_fine_pen_is_a_railing_only_where_there_are_stairs(stair: bool, height: int) -> None:
    """Vách nét mảnh giữa phòng khách và lối đi là lan can khi chỗ đó có thang; căn hộ không thang thì là vách."""
    assert _heights(_split_flat(pen=4, said="P. KHÁCH", stair=stair))["NGAN"] == height


def test_upper_floor_that_mentions_the_ground_level_is_not_the_ground_floor() -> None:
    """Ghi chú "xuống P. khách ±0.000" trên mặt bằng tầng 2: cửa ra ban công vẫn là cửa, không thành cổng rào."""
    walls = (*_HOUSE[:4], _wall("DUOI", (0, 7000), (6000, 7000), thick=110))
    layer = _layer(_yard("lô gia", "loggia"), walls, [_opening("CUA", "DUOI", 2000)])
    texts = [
        _text("BAN CÔNG", (3000, 5500)),
        _text("xuống P. khách +-0.000", (3000, 2000)),
        _text("+3.600", (500, 500)),
    ]
    assert _heights(_settle(layer, texts))["DUOI"] == DEFAULT_WALL_HEIGHT_MM


@pytest.mark.parametrize("ground", [True, False], ids=["cong_lua_tang_tret", "san_thuong"])
def test_sliding_door_on_a_parapet_is_a_gate_only_on_the_ground_floor(ground: bool) -> None:
    """Hai nét lan can sân thượng bị đọc thành cửa lùa → bỏ cửa, giữ lan can; tầng ±0.000 thì là cổng lùa."""
    gate = _opening("CONG", "DUOI", 2000).model_copy(update={"swing": "sliding"})
    texts = [_text("SÂN THƯỢNG", (3000, 5500)), *([_text("+-0.000", (3000, 2000))] if ground else [])]
    built = _settle(_layer(_yard("sân thượng"), openings=[gate]), texts, _page(_HOUSE[:2]))
    assert _heights(built)["DUOI"] < 2000
    assert [item.id for item in built.openings] == ([gate.id] if ground else [])


def _loggias(split: Wall, second: Room | None = None) -> SpatialLayer:
    """Nhà và hai lô gia cạnh nhau, vách `split` ở giữa; `second` thay phòng bên phải."""
    left = _room("lô gia", (110, 4110), (2890, 6890), "loggia")
    right = second or _room("lô gia 2", (3110, 4110), (5890, 6890), "loggia")
    return SpatialLayer(walls=(*_HOUSE, split), openings=(), rooms=(_INSIDE, left, right), furniture=())


@pytest.mark.parametrize(("pen", "height"), [(4, RAILING_MM), (6, DEFAULT_WALL_HEIGHT_MM)])
@pytest.mark.parametrize("shaft", [False, True], ids=["lo_gia", "hop_ky_thuat"])
def test_fine_pen_between_two_outdoor_strips_is_a_railing(shaft: bool, pen: int, height: int) -> None:
    """Vách giữa hai lô gia (can07), hay giữa lô gia và bồn cây máy gọi là hộp kỹ thuật: nét bút lan can thì thấp."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000))
    strip = _room("hộp kỹ thuật", (3110, 4110), (5890, 6890), "utility") if shaft else None
    texts = [_text("BAN CÔNG", (1500, 5500)), *([] if shaft else [_text("LÔ GIA", (4500, 5500))])]
    built = _settle(_loggias(split, strip), texts, _pen_page(dict.fromkeys(_HOUSE, 6) | {split: pen}))
    assert _heights(built)["NGAN"] == height


def test_shaft_named_on_the_drawing_keeps_its_wall() -> None:
    """Chữ HỘP KỸ THUẬT in trên bản vẽ là hộp kỹ thuật thật: vách của nó xây kín."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000))
    strip = _room("hộp kỹ thuật", (3110, 4110), (5890, 6890), "utility")
    texts = [_text("BAN CÔNG", (1500, 5500)), _text("HỘP KỸ THUẬT", (4500, 5500))]
    built = _settle(_loggias(split, strip), texts, _pen_page(dict.fromkeys(_HOUSE, 6) | {split: 4}))
    assert _heights(built)["NGAN"] == DEFAULT_WALL_HEIGHT_MM


def test_fence_word_in_a_strip_makes_it_a_yard() -> None:
    """Dải trước nhà máy gọi là phòng tắm mà có chữ RÀO SẮT (anh14): tường ngoài của dải là rào thấp."""
    walls = (*_HOUSE[:4], _wall("DUOI", (0, 7000), (6000, 7000), thick=110))
    layer = _layer(_yard("phòng tắm", "bathroom"), walls)
    assert _heights(_settle(layer))["DUOI"] == DEFAULT_WALL_HEIGHT_MM
    assert _heights(_settle(layer, [_text("RÀO SẮT SƠN ĐEN", (3000, 5500))]))["DUOI"] == RAILING_MM


def test_glass_thin_rail_beside_stairs_needs_no_pen() -> None:
    """Tay vịn mảnh hơn mọi vách xây (hai nét dính nhau, không đo được cỡ bút) cạnh thang vẫn là lan can."""
    split = _wall("NGAN", (3000, 4000), (3000, 7000), thick=60)
    rooms = (
        _INSIDE,
        _room("phòng khách", (110, 4110), (2890, 6890), "livingRoom"),
        _room("hành lang", (3110, 4110), (5890, 6890), "corridor"),
    )
    layer = SpatialLayer(walls=(*_HOUSE, split), openings=(), rooms=rooms, furniture=(_stair((1500, 5500)),))
    assert _heights(_settle(layer, page=_page(_HOUSE, (split,))))["NGAN"] == RAILING_MM


@pytest.mark.parametrize(("thick", "height"), [(60, RAILING_MM), (220, DEFAULT_WALL_HEIGHT_MM)])
def test_short_piece_outside_every_room_is_low_only_when_thin(thick: int, height: int) -> None:
    """Mẩu 0,5 m ngoài mọi phòng trên tầng trệt: mảnh hơn mọi vách xây là đầu lan can hiên (1100, không phải rào)."""
    piece = _wall("MAU", (6000, 7000), (6500, 7000), thick=thick)
    layer = _layer(_yard("sân vườn"), (*_HOUSE, piece))
    assert _heights(_settle(layer, page=_page((*_HOUSE, piece)), storey="+-0.000"))["MAU"] == height


def test_project_says_ground_floor_when_the_level_mark_is_unreadable() -> None:
    """Không đọc được chữ ±0.000 (NO-1153): dự án báo tầng trệt thì cổng lùa trên rào vẫn được giữ."""
    gate = _opening("CONG", "DUOI", 2000).model_copy(update={"swing": "sliding"})
    layer = _layer(_yard("sân thượng"), openings=[gate])
    texts = [_text("SÂN THƯỢNG", (3000, 5500)), _text("+3.300", (-1500, -1500))]
    clock = FakeClock(start=datetime(2026, 1, 1, tzinfo=UTC))
    for ground in (True, False):
        built = settle_low_walls(
            layer, texts=texts, page=_page(_HOUSE[:2]), scaling=Scaling(_SCALE, _SCALE), clock=clock, ground=ground
        )
        assert bool(built.openings) is ground
