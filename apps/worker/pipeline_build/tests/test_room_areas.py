"""Test `room_areas.fit_printed_areas`: chia không gian mở theo diện tích ghi trên bản vẽ (PHONG-01).

Mặt bằng dựng tay, mm; tường dày 200 nên thông thủy một ô khép kín = (rộng - 200) x (sâu - 200).
"""

from collections.abc import Sequence
from itertools import pairwise, permutations
from typing import Any

import numpy as np
import pytest
import shapely

from apps.worker.pipeline_build.ids import new_spatial_id
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.room_areas import (
    PlanMarks,
    RoomSeed,
    fit_printed_areas,
    grid_axes,
    join_unnamed,
    settle_balconies,
    split_on_axes,
    without_axes,
    without_leftovers,
)
from packages.domain.spatial import Point, Segment, Wall
from packages.testing.fixtures.clock import FakeClock

Line = tuple[tuple[int, int], tuple[int, int]]


def _walls(clock: FakeClock, lines: Sequence[Line]) -> list[Wall]:
    """Tường dày 200 mm theo tim `lines`."""
    return [
        Wall(
            id=new_spatial_id("wall", clock),
            level_id="L-0000000000000000000000000",
            centreline=Segment(start=Point(x=a[0], y=a[1]), end=Point(x=b[0], y=b[1])),
            thickness_mm=200,
            height_mm=3600,
            kind="partition",
            opening_ids=(),
            confidence=0.9,
            source="ai",
            reviewed=False,
        )
        for a, b in lines
    ]


def _frame(width: int, depth: int) -> list[Line]:
    """Bốn tường quanh ô `width` x `depth` góc gốc."""
    corners = [(0, 0), (width, 0), (width, depth), (0, depth), (0, 0)]
    return list(pairwise(corners))


def _seed(x: float, y: float, m2: float | None, pull: int = 0) -> RoomSeed:
    """Nhãn chữ 1000 x 200 mm tâm `(x, y)`."""
    return RoomSeed(shapely.Point(x, y), shapely.box(x - 500, y - 100, x + 500, y + 100), m2, pull)


def _fit(
    walls: Sequence[Wall],
    rooms: Sequence[shapely.Polygon],
    seeds: Sequence[RoomSeed],
    *,
    borders: Sequence[Line] = (),
    things: Sequence[tuple[float, float]] = (),
    page: PageRaster | None = None,
    axes: Sequence[Line] = (),
) -> list[tuple[float, float, float, float]]:
    """Hộp bao (mm, làm tròn 50) các phòng sau khi chia, tăng dần."""
    edges, grid = ([shapely.LineString(line) for line in lines] for lines in (borders, axes))
    marks = PlanMarks((), edges, seeds, [shapely.Point(p) for p in things], grid)
    fitted = fit_printed_areas(rooms, walls, marks, page=page, mm_per_px=10.0)
    rounded = [[50 * round(v / 50) for v in room.bounds] for room in fitted]
    return sorted((x0, y0, x1, y1) for x0, y0, x1, y1 in rounded)


def _stub_plan(clock: FakeClock) -> tuple[list[Wall], shapely.Polygon]:
    """Không gian mở 10 x 5 m, tường cụt dài 1 m từ mép trên ở x = 6000: hai phòng nối nhau qua khe 4 m."""
    return _walls(clock, [*_frame(10000, 5000), ((6000, 0), (6000, 1000))]), shapely.box(0, 0, 10000, 5000)


def test_wide_opening_splits_at_the_stub_the_printed_areas_point_to(fake_clock: FakeClock) -> None:
    """Khe 4 m (> 2,5 m) vẫn cắt ở đường tường cụt kéo dài khi số ghi đúng thông thủy hai bên."""
    walls, room = _stub_plan(fake_clock)
    seeds = [_seed(3000, 2500, 27.8), _seed(8000, 2500, 18.2)]
    assert _fit(walls, [room], seeds) == [(0, 0, 6000, 5000), (6000, 0, 10000, 5000)]


def test_unprinted_neighbour_keeps_the_rest(fake_clock: FakeClock) -> None:
    """Chỉ một nhãn ghi diện tích: nó được đúng vùng, HÀNH LANG không ghi số giữ phần còn lại."""
    walls, room = _stub_plan(fake_clock)
    assert _fit(walls, [room], [_seed(3000, 2500, 27.8), _seed(8000, 2500, None)]) == [
        (0, 0, 6000, 5000),
        (6000, 0, 10000, 5000),
    ]


def test_area_without_any_border_keeps_the_room(fake_clock: FakeClock) -> None:
    """Số ghi không khớp đường nào, không nét vẽ, tổng không khớp → không đoán, trả đúng đối tượng phòng cũ."""
    walls, room = _stub_plan(fake_clock)
    marks = PlanMarks((), (), [_seed(3000, 2500, 21.0), _seed(8000, 2500, None)], ())
    fitted = fit_printed_areas([room], walls, marks, page=None, mm_per_px=10.0)
    assert len(fitted) == 1
    assert fitted[0] is room


def test_no_printed_area_or_no_wall_changes_nothing(fake_clock: FakeClock) -> None:
    """Bản vẽ không ghi diện tích, hay tầng không tường → phòng y nguyên."""
    walls, room = _stub_plan(fake_clock)
    assert _fit(walls, [room], [_seed(3000, 2500, None)]) == [(0, 0, 10000, 5000)]
    assert _fit([], [room], [_seed(3000, 2500, 27.8)]) == [(0, 0, 10000, 5000)]


def test_matching_room_is_left_alone(fake_clock: FakeClock) -> None:
    """Phòng đã đúng số ghi (9,8 x 4,8 m trừ tường cụt) không bị cắt dù có tường cụt và nhãn phụ không ghi số."""
    walls, room = _stub_plan(fake_clock)
    assert _fit(walls, [room], [_seed(3000, 2500, 46.9), _seed(8000, 2500, None)]) == [(0, 0, 10000, 5000)]


def test_strip_without_marks_splits_when_all_areas_sum_up(fake_clock: FakeClock) -> None:
    """Dãy khách-ăn-bếp không vách, không nét: tổng ba số ghi đúng thông thủy cả dãy → cắt đúng chỗ từng số."""
    walls = _walls(fake_clock, _frame(12200, 4200))
    seeds = [_seed(2000, 2000, 20.0), _seed(6500, 2000, 12.0), _seed(10500, 2000, 16.0)]
    assert _fit(walls, [shapely.box(0, 0, 12200, 4200)], seeds) == [
        (0, 0, 5100, 4200),
        (5100, 0, 8100, 4200),
        (8100, 0, 12200, 4200),
    ]


def test_strip_with_one_label_unprinted_is_not_guessed(fake_clock: FakeClock) -> None:
    """Cùng dãy, một nhãn không ghi số: tổng không kiểm được và không nét vẽ → giữ một phòng."""
    walls = _walls(fake_clock, _frame(12200, 4200))
    seeds = [_seed(2000, 2000, 20.0), _seed(6500, 2000, None), _seed(10500, 2000, 16.0)]
    assert _fit(walls, [shapely.box(0, 0, 12200, 4200)], seeds) == [(0, 0, 12200, 4200)]


_KITCHEN_STUB: Line = ((4000, 0), (4000, 500))
_OPEN_PLAN = (0, 0, 8000, 6000)
_KITCHEN = [(0, 0, 4000, 3000), (0, 0, 8000, 6000)]


@pytest.mark.parametrize(
    ("living", "expected"),
    [
        pytest.param(33.9, _KITCHEN, id="tong-dung"),
        pytest.param(35.9, _KITCHEN, id="hut-4-phan-tram"),
        pytest.param(39.0, [_OPEN_PLAN], id="hut-10-phan-tram"),
        pytest.param(31.0, [_OPEN_PLAN], id="thua-7-phan-tram"),
        pytest.param(None, [_OPEN_PLAN], id="khach-khong-ghi-so"),
    ],
)
def test_open_kitchen_in_a_corner_needs_the_areas_to_sum_up(
    fake_clock: FakeClock, living: float | None, expected: list[tuple[int, int, int, int]]
) -> None:
    """Bếp mở một góc phòng khách, chỉ có tường cụt 0,5 m: tổng số ghi đúng cả vùng thì cạnh kia suy từ số ghi."""
    walls = _walls(fake_clock, [*_frame(8000, 6000), _KITCHEN_STUB])
    seeds = [_seed(6000, 4500, living), _seed(1800, 1500, 11.3)]
    assert _fit(walls, [shapely.box(*_OPEN_PLAN)], seeds) == expected


def test_smallest_area_of_an_open_plan_is_placed_first(fake_clock: FakeClock) -> None:
    """Khách, sảnh, bếp chung một vùng: sảnh xét trước thì ranh lệch 0,2 m vào bếp, nên số nhỏ nhất được đặt trước."""
    walls = _walls(fake_clock, [*_frame(8000, 6000), ((3000, 0), (3000, 500)), ((4000, 6000), (4000, 5500))])
    seeds = [_seed(6800, 3000, 28.9), _seed(2000, 4750, 9.3), _seed(1500, 1250, 6.9)]
    for order in permutations(seeds):
        assert (0, 0, 3000, 2500) in _fit(walls, [shapely.box(*_OPEN_PLAN)], order)


def _page_with_line(x_px: int | None) -> PageRaster:
    """Trang trắng 1300 x 500 px (10 mm/px), một nét đứng ở cột `x_px`."""
    gray = np.full((500, 1300), 255, np.uint8)
    if x_px is not None:
        gray[:, x_px] = 0
    return PageRaster(gray=gray, walls=np.zeros_like(gray, dtype=np.bool_))


def test_drawn_line_backs_a_solved_cut(fake_clock: FakeClock) -> None:
    """Vết cắt suy từ số ghi có nét vẽ (mép thang) nằm đúng chỗ → nhận; nét ở chỗ khác hay trang trắng → giữ."""
    walls = _walls(fake_clock, _frame(12200, 4200))
    room, seeds = shapely.box(0, 0, 12200, 4200), [_seed(2000, 2000, 20.0), _seed(9000, 2000, None)]
    cut = [(0, 0, 5100, 4200), (5100, 0, 12200, 4200)]
    assert _fit(walls, [room], seeds, page=_page_with_line(510)) == cut
    assert _fit(walls, [room], seeds, page=_page_with_line(700)) == [(0, 0, 12200, 4200)]
    assert _fit(walls, [room], seeds, page=_page_with_line(None)) == [(0, 0, 12200, 4200)]


def test_stair_edge_is_a_border(fake_clock: FakeClock) -> None:
    """Mép hộp thang cắt sảnh khỏi ô thang như một đường tường."""
    walls = _walls(fake_clock, _frame(9000, 3000))
    seeds = [_seed(6500, 1500, 13.7)]
    room = shapely.box(0, 0, 9000, 3000)
    assert _fit(walls, [room], seeds) == [(0, 0, 9000, 3000)]
    assert _fit(walls, [room], seeds, borders=[((4000, 200), (4000, 2800))]) == [
        (0, 0, 4000, 3000),
        (4000, 0, 9000, 3000),
    ]


def test_small_room_takes_the_open_neighbour(fake_clock: FakeClock) -> None:
    """Phòng thiếu diện tích vì vách ảo đặt sai: gộp phòng kề qua cạnh hở rồi cắt lại đúng tường cụt."""
    walls, _ = _stub_plan(fake_clock)
    rooms = [shapely.box(0, 0, 4000, 5000), shapely.box(4000, 0, 10000, 5000)]
    assert _fit(walls, rooms, [_seed(2000, 2500, 27.8), _seed(8000, 2500, None)]) == [
        (0, 0, 6000, 5000),
        (6000, 0, 10000, 5000),
    ]


def test_nearly_right_room_is_not_traded_for_a_closer_match(fake_clock: FakeClock) -> None:
    """anh13 T2: phòng khách một mình một nhãn, hụt 4 % so với số ghi, giữ nguyên dù hành lang kề nó cộng nửa phòng
    khớp đúng số ghi (tường cụt x = 6230)."""
    walls = _walls(fake_clock, [*_frame(10000, 5000), ((6230, 0), (6230, 500))])
    rooms = [shapely.box(0, 0, 4000, 5000), shapely.box(4000, 0, 10000, 5000)]
    kept = [(0, 0, 4000, 5000), (4000, 0, 10000, 5000)]
    assert _fit(walls, rooms, [_seed(2000, 2500, None), _seed(5000, 2500, 29.4)]) == kept


def test_walled_neighbour_is_never_taken(fake_clock: FakeClock) -> None:
    """Phòng kề qua tường thật không nhập vào dù số ghi lớn hơn phòng."""
    walls = _walls(fake_clock, [*_frame(10000, 5000), ((4000, 0), (4000, 5000)), ((6000, 0), (6000, 1000))])
    rooms = [shapely.box(0, 0, 4000, 5000), shapely.box(4000, 0, 10000, 5000)]
    assert _fit(walls, rooms, [_seed(2000, 2500, 27.8)]) == [(0, 0, 4000, 5000), (4000, 0, 10000, 5000)]


def test_furniture_decides_between_two_equal_regions(fake_clock: FakeClock) -> None:
    """Hai tường cụt đối xứng cho hai vùng cùng đúng số ghi quanh nhãn ở giữa: phòng khách lấy phía có bàn ghế, sảnh
    lấy phía kia."""
    walls = _walls(fake_clock, [*_frame(10000, 5000), ((4000, 0), (4000, 1000)), ((6000, 0), (6000, 1000))])
    room, sofa = shapely.box(0, 0, 10000, 5000), [(9000.0, 3500.0), (8500.0, 2000.0)]
    left, right = (0, 0, 6000, 5000), (4000, 0, 10000, 5000)
    assert right in _fit(walls, [room], [_seed(5000, 2500, 27.6, pull=1)], things=sofa)
    assert left in _fit(walls, [room], [_seed(5000, 2500, 27.6, pull=-1)], things=sofa)


def test_border_through_a_label_is_refused(fake_clock: FakeClock) -> None:
    """Đường ranh chạy qua chữ của nhãn khác không phải ranh giới phòng."""
    walls, room = _stub_plan(fake_clock)
    assert _fit(walls, [room], [_seed(3000, 2500, 27.8), _seed(6200, 3500, None)]) == [(0, 0, 10000, 5000)]


def test_open_leftover_outside_the_house_is_dropped(fake_clock: FakeClock) -> None:
    """Phần thừa không tên, hở ba phía (khoảng ngoài nhà bị khép nhầm vào phòng) bỏ; có nhãn thì giữ."""
    walls = _walls(
        fake_clock, [((0, 0), (0, 5000)), ((0, 0), (6000, 0)), ((0, 5000), (6000, 5000)), ((6000, 0), (6000, 900))]
    )
    room = shapely.box(0, 0, 9000, 5000)
    assert _fit(walls, [room], [_seed(3000, 2500, 27.8)]) == [(0, 0, 6000, 5000)]
    assert _fit(walls, [room], [_seed(3000, 2500, 27.8), _seed(7500, 2500, None)]) == [
        (0, 0, 6000, 5000),
        (6000, 0, 9000, 5000),
    ]


def test_rounded_area_does_not_shave_the_room(fake_clock: FakeClock) -> None:
    """OCR mất số lẻ ("5 m²" của phòng 5,29) lệch quá dung sai nhưng không cắt bớt dải mép phòng."""
    walls = _walls(fake_clock, _frame(2500, 2500))
    room = shapely.box(0, 0, 2500, 2500)
    assert _fit(walls, [room], [_seed(1250, 1250, 5.0)], page=_page_with_line(227)) == [(0, 0, 2500, 2500)]


def test_corner_hall_open_on_two_sides_needs_the_axes(fake_clock: FakeClock) -> None:
    """Sảnh góc nhà hở trọn hai mặt (49 % chu vi): đường trục nối các đầu tường thì cắt, không có trục thì giữ."""
    walls = _walls(fake_clock, [*_frame(10000, 9000), ((6000, 5000), (6000, 9000)), ((9600, 5000), (10000, 5000))])
    room, seeds = shapely.box(0, 0, 10000, 9000), [_seed(2000, 2000, 28.9), _seed(8000, 2000, None)]
    axes: list[Line] = [((0, 5000), (10000, 5000)), ((6000, 0), (6000, 9000))]
    assert (0, 0, 6000, 5000) in _fit(walls, [room], seeds, axes=axes)
    assert _fit(walls, [room], seeds, axes=axes[:1]) == [(0, 0, 10000, 9000)]
    assert _fit(walls, [room], seeds) == [(0, 0, 10000, 9000)]


def test_two_printed_rooms_share_the_strip_below_an_axis(fake_clock: FakeClock) -> None:
    """Sảnh và phòng khách chung dải dưới trục, hành lang phía trên không ghi số: tổng hai số ghi đúng dải → cắt cả ba;
    tổng không đúng thì giữ."""
    walls = _walls(fake_clock, [*_frame(10000, 8000), ((9600, 4000), (10000, 4000))])
    room, axes = shapely.box(0, 0, 10000, 8000), [((0, 4000), (10000, 4000))]
    seeds = [_seed(1500, 2000, 12.0), _seed(7000, 2000, 26.2), _seed(5000, 6000, None)]
    assert _fit(walls, [room], seeds, axes=axes) == [(0, 0, 3200, 4000), (0, 4000, 10000, 8000), (3200, 0, 10000, 4000)]
    wrong = [_seed(1500, 2000, 12.0), _seed(7000, 2000, 20.0), _seed(5000, 6000, None)]
    assert _fit(walls, [room], wrong, axes=axes) == [(0, 0, 10000, 8000)]


def test_wall_line_beats_a_stair_edge_stretched_past_the_stairs(fake_clock: FakeClock) -> None:
    """Đường tường và mép thang kéo dài cùng cho vùng đúng số ghi: mép thang chỉ là ranh ở thang nên thua."""
    walls = _walls(fake_clock, [*_frame(9000, 8000), ((8000, 4000), (9000, 4000))])
    fitted = _fit(
        walls,
        [shapely.box(0, 0, 9000, 8000)],
        [_seed(2000, 2000, 34.3), _seed(7000, 6500, None)],
        borders=[((4500, 5000), (4500, 7000))],
    )
    assert fitted == [(0, 0, 9000, 4000), (0, 4000, 9000, 8000)]


def test_leftover_already_divided_by_a_wall_becomes_two_rooms(fake_clock: FakeClock) -> None:
    """Hai phòng chỉ thông nhau vòng qua sảnh: sảnh tách ra thì bức tường giữa chúng chia hẳn phần thừa."""
    stub, middle = ((9500, 4000), (10000, 4000)), ((4000, 4000), (4000, 8000))
    walls = _walls(fake_clock, [*_frame(10000, 8000), stub, middle])
    seeds = [_seed(2000, 2000, 38.2), _seed(2000, 6000, None), _seed(8000, 6000, None)]
    assert _fit(walls, [shapely.box(0, 0, 10000, 8000)], seeds) == [
        (0, 0, 10000, 4000),
        (0, 4000, 4000, 8000),
        (4000, 4000, 10000, 8000),
    ]


def test_grid_axes_cross_the_house_and_leave_on_both_sides() -> None:
    """Nét gạch chấm (4 mực, 1 trắng) suốt nhà và ló hai phía là trục; nét gióng ló một phía, nét chỉ trong nhà thì
    không; trang thiếu, khung thiếu → rỗng."""
    gray = np.full((800, 1000), 255, np.uint8)
    dash = np.arange(1000) % 5 < 4
    gray[300, dash] = 120  # trục ngang
    gray[dash[:800], 500] = 120  # trục dọc
    gray[400, :800] = 0  # nét gióng từ trái, dừng ở mép phải nhà
    gray[500, 200:800] = 0  # mép gạch lát trong nhà
    page = PageRaster(gray=gray, walls=np.zeros_like(gray, dtype=np.bool_))
    frame = (200.0, 150.0, 800.0, 650.0)
    assert [line.bounds for line in grid_axes(page, frame, 10.0)] == [(200, 300, 800, 300), (500, 150, 500, 650)]
    assert grid_axes(None, frame, 10.0) == ()
    assert grid_axes(page, None, 10.0) == ()
    assert grid_axes(page, (0.0, 0.0, 999.0, 799.0), 10.0) == ()
    # Xoá trục khỏi trang gốc: nét khác giữ nguyên, nét xám thành mực, nhiễu nền (> 225) thành giấy.
    axes = grid_axes(page, frame, 10.0)
    gray[600, 100:900], gray[700, 100:900], gray[300, 300:390] = 200, 240, 0
    raw = without_axes(page, axes)
    assert raw is not None
    assert [row for row in range(800) if (raw[row] == 0).mean() > 0.5] == [400, 500, 600]
    assert (np.flatnonzero(raw[300, 200:800] == 0) == np.arange(100, 190)).all()  # cánh cửa đen nằm đúng trên trục
    assert (raw[151:390, 500] == 255).all()  # nét đen cắt trục (hàng 400, 500) thì giữ
    assert without_axes(None, ()) is None


def test_axis_and_stair_edge_back_an_exact_corner_room(fake_clock: FakeClock) -> None:
    """Phòng ăn góc nhà hở hai mặt: trục một phía, mép thang phía kia, số ghi đúng → cắt; hai mép thang thì không."""
    walls = _walls(fake_clock, [*_frame(10000, 9000), ((9600, 4000), (10000, 4000))])
    room, seeds = shapely.box(0, 0, 10000, 9000), [_seed(8000, 7000, 23.5), _seed(2000, 2000, None)]
    side, top = ((5000, 4500), (5000, 8500)), ((5000, 4000), (9800, 4000))
    assert (5000, 4000, 10000, 9000) in _fit(walls, [room], seeds, borders=[side], axes=[((0, 4000), (10000, 4000))])
    free = _walls(fake_clock, _frame(10000, 9000))
    assert _fit(free, [room], seeds, borders=[side, top]) == [(0, 0, 10000, 9000)]


def _on_axes(
    walls: Sequence[Wall],
    room: shapely.Polygon,
    seeds: Sequence[RoomSeed],
    axes: Sequence[Line],
    borders: Sequence[shapely.LineString] = (),
) -> list[tuple[float, float, float, float]]:
    """Hộp bao các phòng sau `split_on_axes`, tăng dần."""
    marks = PlanMarks((), borders, seeds, (), [shapely.LineString(axis) for axis in axes])
    return sorted(part.bounds for part in split_on_axes([room], walls, marks, 10.0))


_AXES: list[Line] = [((0, 4000), (10000, 4000)), ((6000, 0), (6000, 9000))]


def test_axis_between_two_labels_splits_whatever_the_opening(fake_clock: FakeClock) -> None:
    """Hai nhãn không ghi số, vách dừng ở trục y = 4000: cắt theo trục dù hở 9,6 m; không đầu tường ở trục, trục đi qua
    chữ, một nhãn, hay phần có số ghi bị hụt thì giữ."""
    room, tip = shapely.box(0, 0, 10000, 9000), ((9600, 4000), (10000, 4000))
    walls, bare = (_walls(fake_clock, [*_frame(10000, 9000), *extra]) for extra in ([tip], []))
    seeds, whole = [_seed(3000, 2000, None), _seed(3000, 6500, None)], [(0, 0, 10000, 9000)]
    assert _on_axes(walls, room, seeds, _AXES) == [(0, 0, 10000, 4000), (0, 4000, 10000, 9000)]
    assert _on_axes(bare, room, seeds, _AXES) == whole
    assert _on_axes(walls, room, [_seed(3000, 4000, None), seeds[1]], _AXES) == whole
    assert _on_axes(walls, room, seeds[:1], _AXES) == whole
    assert _on_axes(walls, room, [_seed(3000, 2000, 50.0), seeds[1]], _AXES) == whole
    assert _on_axes(walls, room, seeds, ()) == whole


def test_axis_across_the_stairs_loses_to_one_beside_them(fake_clock: FakeClock) -> None:
    """Hai trục cùng tách được hai nhãn: trục ngắn hơn cắt ngang vế thang thì nhường trục đi cạnh thang."""
    stubs = [((9600, 4000), (10000, 4000)), ((6000, 0), (6000, 400))]
    walls = _walls(fake_clock, [*_frame(10000, 9000), *stubs])
    seeds = [_seed(3000, 2000, None), _seed(8000, 6500, None)]
    ring = shapely.box(5500, 6500, 6500, 8000).exterior.coords
    stairs = [shapely.LineString(edge) for edge in pairwise(ring)]
    room = shapely.box(0, 0, 10000, 9000)
    assert _on_axes(walls, room, seeds, _AXES) == [(0, 0, 6000, 9000), (6000, 0, 10000, 9000)]
    assert _on_axes(walls, room, seeds, _AXES, stairs) == [(0, 0, 10000, 4000), (0, 4000, 10000, 9000)]


def _join(
    walls: Sequence[Wall],
    seeds: Sequence[RoomSeed],
    *,
    divider: int | None = None,
    slip: int = 0,
    page: bool = True,
    doorway: int = 0,
    doors: Sequence[shapely.Polygon] = (),
    wet: Sequence[tuple[float, float]] = (),
) -> list[tuple[float, float]]:
    """Hành lang 9 x 1,7 m bị khép ngang ở x = 3000 và 6000 thành ba ô, sau `join_unnamed`: khoảng x từng phòng.
    `divider`: cột px có tường trên trang, chừa `doorway` px giữa; `slip`: ô giữa hụt cạnh trái ngần này mm."""
    mask = np.zeros((200, 920), dtype=np.bool_)
    mask[[0, 169], :900] = mask[:170, [0, 899]] = True
    if divider is not None:
        mask[:170, divider - 5 : divider + 6] = True
        mask[20 : 20 + doorway, divider - 5 : divider + 6] = False
    raster = PageRaster(gray=np.where(mask, 0, 255).astype(np.uint8), walls=mask)
    rooms = [shapely.box(0, 0, 3000, 1700), shapely.box(3000 + slip, 0, 6000, 1700), shapely.box(6000, 0, 9000, 1700)]
    marks = PlanMarks(
        [shapely.LineString([(x, 0), (x, 1700)]) for x in (3000, 6000)],
        (),
        seeds,
        (),
        (),
        doors,
        [shapely.Point(p) for p in wet],
    )
    joined = join_unnamed(rooms, walls, marks, page=raster if page else None, mm_per_px=10.0)
    return sorted((round(room.bounds[0]), round(room.bounds[2])) for room in joined)


THREE = [(0, 3000), (3000, 6000), (6000, 9000)]


@pytest.mark.parametrize(
    ("m2", "found"),
    [(13.2, [(0, 9000)]), (9.0, [(0, 6000), (6000, 9000)]), (6.5, THREE), (4.5, THREE), (None, THREE)],
    ids=["du-ca-ba", "chi-mot-manh", "manh-qua-to", "da-du", "khong-ghi-so"],
)
def test_short_corridor_takes_back_unnamed_pieces_up_to_the_printed_area(
    fake_clock: FakeClock, m2: float | None, found: list[tuple[float, float]]
) -> None:
    """Đoạn khép ngang chỗ hẹp không phải tường: ghép từng mảnh không tên tới khi đủ, không quá số ghi (tt046)."""
    assert _join(_walls(fake_clock, _frame(9000, 1700)), [_seed(1500, 850, m2)]) == found


def test_piece_behind_a_wall_or_with_a_name_is_not_taken(fake_clock: FakeClock) -> None:
    """Trang có tường ở ranh, mảnh có tên riêng, hay không có trang để xem: giữ nguyên ba phòng."""
    walls, hall = _walls(fake_clock, _frame(9000, 1700)), _seed(1500, 850, 13.2)
    assert _join(walls, [hall], divider=300) == THREE
    assert _join(walls, [hall, _seed(4500, 850, None)]) == THREE
    assert _join(walls, [hall], page=False) == THREE


@pytest.mark.parametrize(
    ("doorway", "door", "found"),
    [
        (60, None, THREE),
        (120, None, [(0, 9000)]),
        (120, shapely.box(2950, 200, 3050, 1400), THREE),
        (120, shapely.box(3000, 0, 4000, 100), [(0, 9000)]),
    ],
    ids=["cua-tren-vach", "loi-thong", "thay-ro-cua", "cua-vuong-goc"],
)
def test_real_door_between_the_two_keeps_the_unnamed_room(
    fake_clock: FakeClock, doorway: int, door: shapely.Polygon | None, found: list[tuple[float, float]]
) -> None:
    """Phòng tắm không ghi tên sau cửa đi không bị phòng khách đang hụt số ghi nuốt mất (ch-12)."""
    walls, hall = _walls(fake_clock, _frame(9000, 1700)), _seed(1500, 850, 13.2)
    assert _join(walls, [hall], divider=300, doorway=doorway, doors=[door] if door else []) == found


def test_piece_a_hair_away_still_joins(fake_clock: FakeClock) -> None:
    """Cạnh chung lệch 10 mm vẫn là hai phòng kề, hợp thành một đa giác liền (tt091)."""
    assert _join(_walls(fake_clock, _frame(9000, 1700)), [_seed(1500, 850, 13.2)], slip=10) == [(0, 9000)]


def test_room_with_two_names_is_left_alone(fake_clock: FakeClock) -> None:
    """Phòng ôm hai nhãn: số ghi của một nhãn không nói gì về cả phòng."""
    seeds = [_seed(800, 850, 13.2), _seed(2300, 850, None)]
    assert _join(_walls(fake_clock, _frame(9000, 1700)), seeds) == THREE


@pytest.mark.parametrize(
    ("wet", "found"),
    [([(4500, 850)], [(0, 3000), (3000, 6000), (6000, 9000)]), ([(1000, 400), (4500, 850), (7000, 850)], [(0, 9000)])],
    ids=["wc-mat-nhan", "cung-la-wc"],
)
def test_piece_with_sanitary_ware_only_joins_a_room_that_has_some(
    fake_clock: FakeClock, wet: list[tuple[float, float]], found: list[tuple[float, float]]
) -> None:
    """WC hẹp mất nhãn, cửa không dò ra: không thành một góc hành lang đang hụt số ghi (tt007)."""
    assert _join(_walls(fake_clock, _frame(9000, 1700)), [_seed(1500, 850, 13.2)], wet=wet) == found


def test_labels_without_an_area_do_not_use_up_the_cap(fake_clock: FakeClock) -> None:
    """Trần nhãn chỉ đếm nhãn có số ghi."""
    blank = [_seed(-5000, 850, None)] * 200
    assert _join(_walls(fake_clock, _frame(9000, 1700)), [*blank, _seed(1500, 850, 13.2)]) == [(0, 9000)]


HOUSE = shapely.box(0, 0, 6000, 4000)
FLOOR = shapely.box(100, 4100, 5900, 5450)
"""Nền ban công 6 x 1,5 m dưới nhà; tường quanh nó dày 200, lan can tim y = 5500 dày 100."""


def _balcony(
    clock: FakeClock, *pieces: shapely.Polygon, rail: Line = ((0, 5500), (6000, 5500))
) -> tuple[list[shapely.Polygon], list[shapely.Polygon]]:
    """Phòng trước và sau `settle_balconies` khi nhà `HOUSE` kèm `pieces` nằm trên ban công."""
    walls = _walls(clock, [*_frame(6000, 4000), ((0, 4000), (0, 5500)), ((6000, 4000), (6000, 5500)), rail])
    rooms = [HOUSE, *pieces]
    return rooms, settle_balconies(rooms, walls, PlanMarks((), (), (), ()), [FLOOR])


@pytest.mark.parametrize(
    "pieces",
    [
        (),
        (shapely.box(0, 4000, 4000, 5500),),
        (shapely.box(0, 4000, 5300, 5500), shapely.box(5300, 4000, 6000, 5500)),
    ],
    ids=["chua-co", "thieu-mot-phan", "bi-cat-doi"],
)
def test_balcony_floor_becomes_one_room_up_to_the_wall_centrelines(
    fake_clock: FakeClock, pieces: tuple[shapely.Polygon, ...]
) -> None:
    _, (house, balcony) = _balcony(fake_clock, *pieces)
    assert house.equals(HOUSE)
    assert balcony.symmetric_difference(shapely.box(0, 4000, 6000, 5500)).area < 1000


def test_balcony_with_a_gap_in_the_rail_does_not_spill_outside(fake_clock: FakeClock) -> None:
    """Lan can hở 2 m: chỗ hở dừng cách nền 50 mm, không lấy dải ngoài trời."""
    _, (_, balcony) = _balcony(fake_clock, rail=((0, 5500), (4000, 5500)))
    assert balcony.symmetric_difference(shapely.box(0, 4000, 6000, 5500)).area < 0.02 * balcony.area


def test_balcony_that_already_is_one_room_is_left_alone(fake_clock: FakeClock) -> None:
    """Phủ thiếu dưới 12 % nền, hay phòng bên lấn dưới 5 %: giữ nguyên đối tượng."""
    before, after = _balcony(fake_clock, shapely.box(0, 4000, 5500, 5500))
    assert [id(room) for room in after] == [id(room) for room in before]


def test_jagged_pixel_outline_becomes_straight(fake_clock: FakeClock) -> None:
    """Mép nền gợn bậc 20 mm theo điểm ảnh, chỗ không có tường: viền phòng vẫn thẳng."""
    steps = [(x, 5450 - 20 * (k % 2)) for k in range(29) for x in (5900 - 200 * k, 5700 - 200 * k)]
    floor = shapely.Polygon([(100, 4100), (5900, 4100), *steps])
    walls = _walls(fake_clock, _frame(6000, 4000))
    (_, balcony) = settle_balconies([HOUSE], walls, PlanMarks((), (), (), ()), [floor])
    assert len(balcony.exterior.coords) < 12


def test_room_standing_inside_a_terrace_is_kept(fake_clock: FakeClock) -> None:
    """Nền sân thượng lấp cả lỗ là buồng thang đứng riêng: buồng thang là phòng, không phải mảnh của sân."""
    stairwell = shapely.box(2000, 4300, 4000, 5200)
    around = shapely.Polygon(shapely.box(0, 4000, 6000, 5500).exterior, [stairwell.exterior])
    before, after = _balcony(fake_clock, around, stairwell)
    assert [id(room) for room in after] == [id(room) for room in before]


def test_without_a_balcony_floor_the_rooms_stay(fake_clock: FakeClock) -> None:
    walls = _walls(fake_clock, _frame(6000, 4000))
    marks = PlanMarks((), (), (), ())
    assert settle_balconies([HOUSE], walls, marks, []) == [HOUSE]
    assert settle_balconies([HOUSE], [], marks, [FLOOR]) == [HOUSE]


def _left(
    clock: FakeClock,
    lines: Sequence[Line],
    *rooms: shapely.Polygon,
    drawn: Sequence[Line] = (),
    doors: Sequence[shapely.Polygon] = (),
    things: Sequence[tuple[float, float]] = (),
    stairs: Sequence[Line] = (),
    words: Sequence[tuple[float, float]] = (),
    unseen: Sequence[Line] = (),
) -> list[tuple[int, ...]]:
    """Hộp bao các phòng sau `without_leftovers`; trang 10 mm/px có tường `lines` và nét mảnh `drawn`, phòng ở
    (5000, 4000) có tên. `unseen`: tường mô hình có mà mặt nạ thiếu."""
    mask, pen = np.zeros((1000, 1200), np.bool_), np.zeros((1000, 1200), np.bool_)
    for target, group, half in ((mask, lines, 10), (pen, drawn, 0)):
        for (x0, y0), (x1, y1) in group:
            target[y0 // 10 - half : y1 // 10 + half + 1, x0 // 10 - half : x1 // 10 + half + 1] = True
    page = PageRaster(gray=np.where(mask | pen, 0, 255).astype(np.uint8), walls=mask)
    marks = PlanMarks(
        (),
        [shapely.LineString(line) for line in stairs],
        [_seed(5000, 4000, 20.0)],
        [shapely.Point(p) for p in things],
        doors=doors,
        words=[shapely.Point(p) for p in words],
    )
    left = without_leftovers(rooms, _walls(clock, [*lines, *unseen]), marks, page=page, mm_per_px=10.0)
    return sorted(tuple(round(v) for v in room.bounds) for room in left)


HALL: list[Line] = [
    ((2000, 2000), (8000, 2000)),
    ((8000, 2000), (8000, 6000)),
    ((2000, 6000), (8000, 6000)),
    ((2000, 2000), (2000, 6000)),
]


@pytest.mark.parametrize(
    ("cut", "partition", "joined"),
    [(2650, False, True), (3000, False, False), (2650, True, False)],
    ids=["dai-hep", "du-rong", "co-tuong-ngan"],
)
def test_slim_strip_goes_back_to_the_room_it_was_cut_from(
    fake_clock: FakeClock, cut: int, partition: bool, joined: bool
) -> None:
    """Dải lòng 550 mm không tường ngăn về phòng bên; đủ rộng để đứng hay có tường (hộp kỹ thuật) thì giữ."""
    lines = [*HALL, ((cut, 2000), (cut, 6000))] if partition else HALL
    strip, room = shapely.box(2000, 2000, cut, 6000), shapely.box(cut, 2000, 8000, 6000)
    whole, apart = [(2000, 2000, 8000, 6000)], [(2000, 2000, cut, 6000), (cut, 2000, 8000, 6000)]
    assert _left(fake_clock, lines, strip, room) == (whole if joined else apart)


def test_slim_closet_behind_a_door_stays(fake_clock: FakeClock) -> None:
    """Tủ sâu 550 mm có cửa suốt mặt: cửa là vách, không phải lối thông."""
    strip, room = shapely.box(2000, 2000, 2650, 6000), shapely.box(2650, 2000, 8000, 6000)
    assert len(_left(fake_clock, HALL, strip, room, doors=[shapely.box(2600, 2100, 2700, 5900)])) == 2


def test_slim_shaft_whose_wall_the_mask_misses_stays(fake_clock: FakeClock) -> None:
    strip, room = shapely.box(2000, 2000, 2650, 6000), shapely.box(2650, 2000, 8000, 6000)
    assert len(_left(fake_clock, HALL, strip, room, unseen=[((2650, 2000), (2650, 6000))])) == 2


@pytest.mark.parametrize("order", list(permutations(range(3))))
def test_two_slim_strips_side_by_side_end_in_one_room(fake_clock: FakeClock, order: tuple[int, ...]) -> None:
    """Dải nhập vào dải: hợp phải được xét tiếp thay cho dải cũ, không thì hai phòng chồng nhau."""
    pieces = [
        shapely.box(2000, 2000, 2350, 6000),
        shapely.box(2350, 2000, 2700, 6000),
        shapely.box(2700, 2000, 8000, 6000),
    ]
    assert _left(fake_clock, HALL, *(pieces[i] for i in order)) == [(2000, 2000, 8000, 6000)]


NICHE: list[Line] = [*HALL, ((8000, 3000), (9500, 3000)), ((8000, 5000), (9500, 5000))]


def _niche(clock: FakeClock, lines: Sequence[Line] = NICHE, right: int = 9500, **marks: Any) -> int:
    """Số phòng còn lại của nhà và hốc 1,5 x 2 m bên phải nó, hở mặt x = `right`."""
    return len(_left(clock, lines, shapely.box(2000, 2000, 8000, 6000), shapely.box(8000, 3000, right, 5000), **marks))


def test_recess_open_to_the_outside_is_not_a_room(fake_clock: FakeClock) -> None:
    assert _niche(fake_clock) == 1


def test_recess_that_may_be_a_room_is_kept(fake_clock: FakeClock) -> None:
    """Có lan can (kể cả lệch 250 mm), chữ, đồ, thang, tường, phòng khác ở phía hở, hay từ 5 m² trở lên: giữ."""
    front = ((9500, 3000), (9500, 5000))
    assert _niche(fake_clock, drawn=[front]) == 2
    assert _niche(fake_clock, drawn=[((9750, 3000), (9750, 5000))]) == 2
    assert _niche(fake_clock, words=[(8800, 4000)]) == 2
    assert _niche(fake_clock, things=[(8800, 4000)]) == 2
    assert _niche(fake_clock, stairs=[((8500, 3300), (8500, 4700))]) == 2
    assert _niche(fake_clock, [*NICHE, front]) == 2
    assert _niche(fake_clock, [*HALL, ((8000, 3000), (10600, 3000)), ((8000, 5000), (10600, 5000))], 10600) == 2
    beyond = shapely.box(9500, 3000, 11000, 5000)
    rooms = shapely.box(2000, 2000, 8000, 6000), shapely.box(8000, 3000, 9500, 5000), beyond
    walls = [*HALL, ((8000, 3000), (11000, 3000)), ((8000, 5000), (11000, 5000)), ((11000, 3000), (11000, 5000))]
    assert len(_left(fake_clock, walls, *rooms)) == 3


def test_leftovers_need_a_page_and_walls(fake_clock: FakeClock) -> None:
    rooms = [shapely.box(0, 0, 500, 4000), shapely.box(500, 0, 6000, 4000)]
    marks = PlanMarks((), (), (), ())
    assert without_leftovers(rooms, _walls(fake_clock, _frame(6000, 4000)), marks, page=None, mm_per_px=10.0) == rooms
