"""`balcony_rails`: trang vẽ tổng hợp 10 mm/px, nhà ở trên, ban công viền nét 1 px ở dưới (NO-1233)."""

import itertools
import math
from decimal import Decimal

import cv2
import numpy as np
import pytest

from apps.worker.pipeline_build.balcony_rails import balcony_rails, balcony_regions
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.tests.helpers import build_wrapped
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, TextPx, WallPx
from packages.testing.fixtures.clock import FakeClock

SIZE = 700
MM = 10.0
WALL = 300
HALF = 11
RECT = [(200, WALL), (200, 450), (500, 450), (500, WALL)]


def _text(text: str, x: float, y: float) -> TextPx:
    return TextPx(text=text, box=BoxPx(x_min=x - 30, y_min=y - 6, x_max=x + 30, y_max=y + 6), confidence=0.9)


def _house(page: np.ndarray, *spans: tuple[int, int]) -> list[WallPx]:
    """Tường nhà ngang tim `WALL`, các khúc `spans`."""
    walls = []
    for low, high in spans:
        page[WALL - HALF : WALL + HALF + 1, low : high + 1] = 1
        ends = {"start": PointPx(x=low, y=WALL), "end": PointPx(x=high, y=WALL)}
        walls.append(WallPx(**ends, thickness_px=2 * HALF, confidence=0.9))
    return walls


def _draw(page: np.ndarray, *points: tuple[int, int]) -> None:
    cv2.polylines(page, [np.array(points, np.int32)], isClosed=False, color=1)


def _label(m2: str) -> list[TextPx]:
    return [_text("BAN CONG", 350, 370), _text(m2, 350, 388)]


def _spans(rails: list[WallPx]) -> list[tuple[int, ...]]:
    return sorted(
        tuple(round(v / 10) for v in (*sorted((w.start.x, w.end.x)), *sorted((w.start.y, w.end.y)))) for w in rails
    )


def test_three_open_sides_become_rails() -> None:
    """Ban công 3 x 1,4 m tựa tường nhà: ba cạnh hở thành lan can chạm tới tường, cạnh nhà thì không."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 600))
    _draw(page, *RECT)
    rails, doors = balcony_rails(page > 0, walls, (), _label("4,1 m2"), MM)
    assert (_spans(rails), doors) == ([(20, 20, 31, 45), (20, 50, 45, 45), (50, 50, 31, 45)], [])


@pytest.mark.parametrize(
    ("name", "m2"),
    [("BAN CONG", "9,2 m2"), ("PHONG NGU", "4,1 m2"), ("BAN CONG", "D2")],
    ids=["lech-so", "phong", "khong-so"],
)
def test_only_a_balcony_whose_printed_area_fits_is_read(name: str, m2: str) -> None:
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 600))
    _draw(page, *RECT)
    texts = [_text(name, 350, 370), _text(m2, 350, 388)]
    assert balcony_rails(page > 0, walls, (), texts, MM) == ([], [])


@pytest.mark.parametrize("y", [450, 900], ids=["tren-net", "ngoai-trang"])
def test_label_without_a_region_is_skipped(y: int) -> None:
    """Tâm chữ rơi đúng nét viền hay ngoài trang: không vùng nào, không lỗi."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 600))
    _draw(page, *RECT)
    texts = [_text("BAN CONG", 350, y), _text("4,1 m2", 350, y + 18)]
    page[430:470] |= y == 450
    ink = page > 0
    assert balcony_rails(ink, walls, (), texts, MM) == ([], [])


def test_slanted_and_round_sides_are_followed() -> None:
    """Góc vát bên trái và góc bo bên phải: có cạnh chéo, mọi đoạn nối liền nhau thành một dải."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 600))
    arc = [(round(430 + 70 * math.cos(a)), round(380 + 70 * math.sin(a))) for a in np.linspace(0, math.pi / 2, 12)]
    _draw(page, (200, WALL), (200, 390), (260, 450), *arc[::-1], (500, WALL))
    rails, _ = balcony_rails(page > 0, walls, (), _label("3,8 m2"), MM)
    slanted = [w for w in rails if min(abs(w.start.x - w.end.x), abs(w.start.y - w.end.y)) > 8]
    assert len(slanted) >= 3
    assert all(a.end == b.start for a, b in itertools.pairwise(rails))


def _missed_door(*, closed: bool) -> tuple[np.ndarray, list[WallPx], list[TextPx]]:
    """Khe 1,2 m giữa ban công và phòng ngủ chỉ vẽ một nét, mô hình không cho hộp nào (tt021)."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 270), (430, 600))
    _draw(page, *RECT)
    _draw(page, (270, WALL), (430, WALL))
    _draw(page, (100, WALL), (100, 100), (600, 100), *([(600, WALL)] if closed else []))
    return page, walls, [*_label("4,5 m2"), _text("PHONG NGU", 350, 200)]


@pytest.mark.parametrize(("closed", "found"), [(True, 1), (False, 0)], ids=["phong-kin", "tran-ra-ngoai"])
def test_line_between_balcony_and_a_named_room_is_a_missed_door(closed: bool, found: int) -> None:
    """Dựng cửa ở khe. Phòng hở làm màu tràn ra mép trang thì không biết bên kia là trong nhà."""
    page, walls, texts = _missed_door(closed=closed)
    _, doors = balcony_rails(page > 0, walls, (), texts, MM)
    assert [(d.label, d.box.x_min < 310, d.box.x_max > 390) for d in doors] == [("door", True, True)] * found


def test_hinged_door_gets_its_wall_but_no_second_door() -> None:
    """Cửa mở quay có hộp gần vuông (cung quét): khe được tường để gắn cửa ấy, không thêm cửa chồng lên."""
    page, walls, texts = _missed_door(closed=True)
    swing = BoxPx(x_min=290, y_min=WALL - 100, x_max=390, y_max=WALL + 5)
    plain, _ = balcony_rails(page > 0, walls, (), texts, MM)
    assert balcony_rails(page > 0, walls, (), texts, MM, (swing,)) == (plain, [])


@pytest.mark.parametrize(("thick_mm", "found"), [(36, 1), (100, 0)], ids=["net-kinh", "tuong"])
def test_glass_read_as_a_scrap_of_wall_does_not_hide_the_door(thick_mm: float, found: int) -> None:
    """Nét kính cửa lùa mô hình đọc thành mẩu tường mỏng, bước sau bỏ đi: khe vẫn phải có cửa (tt061)."""
    page, walls, texts = _missed_door(closed=True)
    ends = {"start": PointPx(x=270, y=WALL), "end": PointPx(x=430, y=WALL)}
    scrap = WallPx(**ends, thickness_px=thick_mm / MM, confidence=1.0)
    assert len(balcony_rails(page > 0, [*walls, scrap], (), texts, MM)[1]) == found


def test_solid_wall_the_model_missed_gets_no_door() -> None:
    """Đoạn giáp phòng tô đặc là tường hay trụ mô hình bỏ sót: thêm tường, không thêm cửa (tt031, tt061)."""
    page, walls, texts = _missed_door(closed=True)
    page[WALL - 2 * HALF : WALL + 1, 270:431] = 1
    rails, doors = balcony_rails(page > 0, walls, (), texts, MM)
    assert (len(rails), doors) == (4, [])


def test_box_beside_the_gap_does_not_hide_the_missed_door() -> None:
    """Hộp cửa chỉ lấn một góc của khe: khe vẫn được cửa, không thành tường kín (tt076)."""
    page, walls, texts = _missed_door(closed=True)
    aside = BoxPx(x_min=200, y_min=WALL - 100, x_max=290, y_max=WALL + 5)
    assert len(balcony_rails(page > 0, walls, (), texts, MM, (aside,))[1]) == 1


def test_court_with_rooms_all_round_gets_a_door_on_each_side() -> None:
    """Sân trời quây kính giữa nhà: cả viền giáp phòng nên là một vòng kín, từng cạnh thành tường kèm cửa."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    _draw(page, (200, 300), (200, 450), (500, 450), (500, 300), (200, 300))
    _draw(page, (60, 160), (60, 590), (640, 590), (640, 160), (60, 160))
    texts = [*_label("4,5 m2"), _text("PHONG NGU", 350, 230)]
    rails, doors = balcony_rails(page > 0, (), (), texts, MM)
    assert (len(rails), len(doors)) == (4, 4)


@pytest.mark.parametrize("turns", range(4))
def test_balcony_cut_by_the_page_edge_keeps_its_rails(turns: int) -> None:
    """Lan can nằm đúng mép trang: viền nới nửa bề dày không được ra toạ độ âm hay thu về một điểm."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    _house(page, (100, 600))
    _draw(page, *RECT)
    page = np.rot90(page[:451], turns).copy()
    tall, wide = page.shape

    def turn(x: float, y: float) -> tuple[float, float]:
        return ((x, y), (y, wide_0 - 1 - x), (wide_0 - 1 - x, tall_0 - 1 - y), (tall_0 - 1 - y, x))[turns]

    tall_0, wide_0 = 451, SIZE
    ends = [turn(100, WALL), turn(600, WALL)]
    walls = [
        WallPx(start=PointPx(x=a, y=b), end=PointPx(x=c, y=d), thickness_px=22, confidence=0.9)
        for (a, b), (c, d) in [ends]
    ]
    x, y = turn(350, 375)
    rails, _ = balcony_rails(page > 0, walls, (), [_text("BAN CONG", x, y - 9), _text("4,1 m2", x, y + 9)], MM)
    assert len(rails) == 3
    assert all(0 <= p.x <= wide and 0 <= p.y <= tall for w in rails for p in (w.start, w.end))


def test_known_opening_is_neither_rail_nor_new_door() -> None:
    """Khe đã có hộp cửa: không thêm lan can hay cửa thứ hai chồng lên."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    walls = _house(page, (100, 270), (430, 600))
    _draw(page, *RECT)
    box = BoxPx(x_min=270, y_min=WALL - HALF, x_max=430, y_max=WALL + HALF)
    rails, doors = balcony_rails(page > 0, walls, (box,), _label("4,1 m2"), MM)
    assert (len(rails), doors) == (3, [])


def _regions(name: str, m2: str, *boxes: BoxPx, pen: int = 100) -> list[tuple[int, ...]]:
    """Hộp bao (dm) các nền ban công của trang có viền `RECT` xám `pen` và cửa `boxes` cắt qua tường nhà."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    _house(page, (100, 260), (400, 600))
    walls = page > 0
    _draw(page, *RECT)
    raster = PageRaster(gray=np.where(page > 0, pen, 255).astype(np.uint8), walls=walls)
    found = [DetectionPx(label="double_door", box=box, confidence=0.9) for box in boxes]
    texts = [_text(name, 350, 370), _text(m2, 350, 388)]
    return [tuple(round(v / 100) for v in region.bounds) for region in balcony_regions(raster, found, texts, MM)]


DOOR = BoxPx(x_min=255, y_min=290, x_max=405, y_max=310)


def test_balcony_floor_is_read_in_millimetres_up_to_its_outline() -> None:
    assert _regions("BAN CONG", "4,1 m2", DOOR) == [(20, 31, 50, 45)]


def test_balcony_floor_needs_a_name_a_fitting_area_and_a_closed_outline() -> None:
    """Số lệch, tên phòng khác, nét quá nhạt, khe cửa không có hộp hay hộp vuông của cánh mở: không đọc."""
    swing = BoxPx(x_min=255, y_min=230, x_max=405, y_max=380)
    assert _regions("BAN CONG", "9,2 m2", DOOR) == []
    assert _regions("PHONG NGU", "4,1 m2", DOOR) == []
    assert _regions("BAN CONG", "4,1 m2", DOOR, pen=200) == []
    assert _regions("BAN CONG", "4,1 m2") == []
    assert _regions("BAN CONG", "4,1 m2", swing) == []


def test_swing_door_box_over_the_balcony_does_not_cut_its_floor() -> None:
    """Hộp gần vuông ôm cả cung cánh mở ra ban công: nền dưới cánh vẫn là ban công."""
    swing = BoxPx(x_min=205, y_min=305, x_max=285, y_max=385)
    assert _regions("BAN CONG", "4,1 m2", DOOR, swing) == [(20, 31, 50, 45)]


def test_balcony_floor_needs_a_page_that_matches_its_wall_mask() -> None:
    page = PageRaster(gray=np.full((9, 9), 255, np.uint8), walls=np.zeros((9, 8), np.bool_))
    assert balcony_regions(None, (), _label("4,1 m2"), MM) == []
    assert balcony_regions(page, (), _label("4,1 m2"), MM) == []


type _Line = tuple[int, int, int, int]


def _built(
    clock: FakeClock, walls: list[_Line], ghosts: list[_Line], texts: list[TextPx], *things: DetectionPx
) -> list[tuple[str, float]]:
    """Tên và m² các phòng dựng từ `walls` (tim, px, dày 200 mm); `ghosts`: tường mô hình đọc ra mà trang không có."""
    mask = np.zeros((1200, 1400), np.uint8)
    for x0, y0, x1, y1 in walls:
        mask[y0 - 10 : y1 + 11, x0 - 10 : x1 + 11] = 1
    spans = [(300, 600), (700, 500), (1000, 400)]
    sizes = [
        TextPx(
            text=str(px * 10), box=BoxPx(x_min=x, y_min=20, x_max=x + 60, y_max=36), confidence=0.9, span_px=float(px)
        )
        for x, px in spans
    ]
    built = build_wrapped(
        walls=[
            WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=20, confidence=0.9)
            for x0, y0, x1, y1 in [*walls, *ghosts]
        ],
        detections=things,
        texts=[*texts, *sizes],
        width_px=1400,
        height_px=1200,
        fallback_mm_per_px=Decimal(10),
        clock=clock,
        page=PageRaster(gray=np.where(mask > 0, 0, 255).astype(np.uint8), walls=mask > 0),
    )
    return sorted((room.name, round(room.area_m2, 1)) for room in built.layer.rooms)


def _box(x0: int, y0: int, x1: int, y1: int) -> list[_Line]:
    return [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]


def test_model_wall_that_is_not_on_the_page_does_not_split_the_balcony(fake_clock: FakeClock) -> None:
    """Mảnh có bồn rửa thì `join_unnamed` không ghép: chỉ nền đọc trên trang cho biết đó là một ban công."""
    sink = DetectionPx(label="sanitary_fixture", box=BoxPx(x_min=900, y_min=780, x_max=950, y_max=820), confidence=0.9)
    walls = [*_box(200, 200, 1000, 700), (200, 900, 1000, 900), (200, 700, 200, 900), (1000, 700, 1000, 900)]
    texts = [_text("PHONG KHACH", 600, 450), _text("BAN CONG", 400, 790), _text("14,0 m2", 400, 808)]
    rooms = _built(fake_clock, walls, [(700, 700, 700, 900)], texts, sink)
    assert rooms == [("lô gia", 16.0), ("phòng khách", 40.0)]


def test_stairwell_standing_on_the_terrace_stays_a_room(fake_clock: FakeClock) -> None:
    walls = [*_box(200, 200, 1200, 1000), *_box(600, 450, 820, 750)]
    texts = [_text("SAN THUONG", 380, 850), _text("68,7 m2", 380, 868), _text("THANG", 710, 600)]
    assert _built(fake_clock, walls, [], texts) == [("buồng thang", 6.6), ("sân thượng", 80.0)]


def test_stairwell_open_to_the_terrace_stays_a_room(fake_clock: FakeClock) -> None:
    """Buồng thang tựa mép sân, lối ra không có nét chắn: màu lan sang vẫn khớp số m² nhưng nền ấy có hai tên."""
    walls = [*_box(200, 200, 1200, 1000), (200, 450, 420, 450), (200, 750, 420, 750), (420, 450, 420, 550)]
    walls.append((420, 650, 420, 750))
    texts = [_text("SAN THUONG", 700, 850), _text("70,1 m2", 700, 868), _text("THANG", 310, 600)]
    door = DetectionPx(label="door", box=BoxPx(x_min=410, y_min=550, x_max=510, y_max=650), confidence=0.9)
    rooms = _built(fake_clock, walls, [], texts, door)
    assert rooms == [("buồng thang", 6.6), ("sân thượng", 73.4)]
