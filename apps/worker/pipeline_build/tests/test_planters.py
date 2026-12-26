"""`planters.add_planters` (KHUNG-01, NO-1130): bồn cây dải gạch chéo có nét bao, 10 mm/px."""

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.low_walls import RAILING_MM
from apps.worker.pipeline_build.planters import add_planters
from apps.worker.pipeline_build.residual import PageRaster
from packages.domain.spatial import Point, Room, Segment, SpatialLayer, Wall
from packages.testing.fixtures.clock import FakeClock

LEVEL_ID = "L-0000000000000000000000000"


def _house(*, yard: bool = False) -> SpatialLayer:
    """Tường ngang 7 m tại y = 1 m và phòng phía trên nó; `yard` thêm một phòng ngay dưới dải bồn."""
    wall = Wall(
        id="W-00000000000001",
        level_id=LEVEL_ID,
        centreline=Segment(start=Point(x=500, y=1000), end=Point(x=7500, y=1000)),
        thickness_mm=220,
        height_mm=3600,
        kind="envelope",
        opening_ids=(),
        confidence=0.9,
        source="ai",
        reviewed=False,
    )
    boxes = [(500, 0, 7500, 1000), *([(500, 2000, 7500, 5000), (500, 1000, 7500, 1600)] if yard else [])]
    rooms = tuple(
        Room(
            id=f"R-0000000000000{index}",
            level_id=LEVEL_ID,
            name=f"phòng {index}",
            usage="other",
            outline=tuple(Point(x=x, y=y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))),
            area_m2=(x1 - x0) * (y1 - y0) / 1e6,
            wall_ids=(),
            confidence=0.9,
            source="ai",
            reviewed=False,
        )
        for index, (x0, y0, x1, y1) in enumerate(boxes)
    )
    return SpatialLayer(walls=(wall,), openings=(), rooms=rooms, furniture=())


def _planter(top: int, bottom: int, left: int, right: int, *, edges: bool = True) -> NDArray[np.uint8]:
    """Trang trắng có một dải gạch chéo xám; `edges` viền hai mặt dài bằng nét đậm 4 px."""
    gray = np.full((800, 800), 255, np.uint8)
    rows, cols = np.indices(gray.shape)
    band = (rows >= top) & (rows < bottom) & (cols >= left) & (cols < right)
    gray[band & ((rows + cols) % 14 < 2)] = 150
    if edges:
        gray[top - 4 : top, left:right] = 0
        gray[bottom : bottom + 4, left:right] = 0
    return gray


def _solid_band() -> NDArray[np.uint8]:
    """Dải tô đặc cùng khổ với bồn: cột, dải màu của tờ quảng cáo (cn-17)."""
    gray = _planter(400, 435, 200, 500)
    gray[400:435, 200:500] = 70
    return gray


def _added(gray: NDArray[np.uint8], clock: FakeClock, layer: SpatialLayer | None = None) -> list[Wall]:
    """Các tường `add_planters` thêm vào lớp."""
    layer = layer or _house()
    page = PageRaster(gray=gray, walls=np.zeros(gray.shape, np.bool_))
    built = add_planters(layer, page, scaling=Scaling(10.0, 10.0), level_id=LEVEL_ID, clock=clock)
    assert built.walls[: len(layer.walls)] == layer.walls
    return list(built.walls[len(layer.walls) :])


@pytest.mark.parametrize(("wide", "thickness"), [(28, 300), (70, 400)], ids=["hep", "rong-hon-400"])
@pytest.mark.parametrize("upright", [False, True], ids=["ngang", "doc"])
def test_hatched_strip_with_two_edges_is_a_low_wall(
    upright: bool, wide: int, thickness: int, fake_clock: FakeClock
) -> None:
    """Dải gạch chéo viền hai bên → một tường thấp đúng tim, dày theo bảng chuẩn, tối đa 400."""
    gray = _planter(400, 400 + wide, 200, 500)
    (wall,) = _added(gray.T.copy() if upright else gray, fake_clock)
    a, b = wall.centreline.start, wall.centreline.end
    across, along = ((a.x, b.x), (a.y, b.y)) if upright else ((a.y, b.y), (a.x, b.x))
    assert across == pytest.approx((4000 + wide * 5,) * 2, abs=40)
    assert along == pytest.approx((2000, 5000), abs=200)
    assert (wall.thickness_mm, wall.height_mm, wall.kind) == (thickness, RAILING_MM, "partition")


@pytest.mark.parametrize(
    "gray",
    [
        pytest.param(_planter(400, 435, 200, 500, edges=False), id="khong-vien"),
        pytest.param(_planter(400, 550, 200, 700), id="rong-1-5-m-la-mai"),
        pytest.param(_planter(300, 400, 300, 440), id="gan-vuong"),
        pytest.param(_planter(400, 435, 200, 290), id="ngan"),
        pytest.param(np.full((800, 800), 255, np.uint8), id="trang-trong"),
        pytest.param(_solid_band(), id="mang-to-dac"),
    ],
)
def test_other_hatching_is_not_a_planter(gray: NDArray[np.uint8], fake_clock: FakeClock) -> None:
    """Gạch chéo không viền, rộng như mái, gần vuông hay ngắn: không thêm gì."""
    assert _added(gray, fake_clock) == []


def test_strip_between_two_rooms_or_already_a_wall_is_skipped(fake_clock: FakeClock) -> None:
    """Dải nằm giữa hai phòng là vách nhà; dải trùng tường đã có thì không thêm lần nữa."""
    assert _added(_planter(160, 200, 200, 600), fake_clock)
    assert _added(_planter(160, 200, 200, 600), fake_clock, _house(yard=True)) == []
    strip, layer = _planter(400, 435, 200, 500), _house()
    known = layer.model_copy(update={"walls": (*layer.walls, *_added(strip, fake_clock))})
    assert _added(strip, fake_clock, known) == []


def test_no_page_or_no_wall_changes_nothing(fake_clock: FakeClock) -> None:
    """Không trang, hay lớp chưa có tường: trả nguyên lớp."""
    layer = _house()
    empty = layer.model_copy(update={"walls": ()})
    page = PageRaster(gray=_planter(400, 435, 200, 500), walls=np.zeros((800, 800), np.bool_))
    for given, scan in ((layer, None), (empty, page)):
        built = add_planters(given, scan, scaling=Scaling(10.0, 10.0), level_id=LEVEL_ID, clock=fake_clock)
        assert built is given


def test_post_with_a_core_shorter_than_the_planter_is_read_whole(fake_clock: FakeClock) -> None:
    """Trụ rào 1,2 m (anh07): gạch chéo hụt hai đầu, chiều dài lấy theo hai nét bao."""
    (wall,) = _added(_planter(400, 433, 200, 320), fake_clock)
    ends = (wall.centreline.start.x, wall.centreline.end.x)
    assert ends == pytest.approx((2000, 3200), abs=40)


def test_corner_of_an_l_shaped_planter_needs_no_inner_edge(fake_clock: FakeClock) -> None:
    """Bồn chữ L (anh25): mép trong của mỗi khúc hở ở góc vì gạch chéo chạy sang khúc kia → vẫn đủ hai khúc."""
    gray = np.full((800, 800), 255, np.uint8)
    rows, cols = np.indices(gray.shape)
    level = (rows >= 400) & (rows < 440) & (cols >= 200) & (cols < 500)
    upright = (cols >= 200) & (cols < 240) & (rows >= 400) & (rows < 600)
    gray[(level | upright) & ((rows + cols) % 14 < 2)] = 150
    gray[396:400, 196:500] = 0
    gray[440:444, 240:500] = 0
    gray[396:600, 196:200] = 0
    gray[440:600, 240:244] = 0
    flat = [wall.centreline.start.y == wall.centreline.end.y for wall in _added(gray, fake_clock)]
    assert sorted(flat) == [False, True]


def test_low_sliver_inside_a_planter_gives_way_to_it(fake_clock: FakeClock) -> None:
    """Mô hình chỉ thấy một mép bồn thành tường thấp mỏng (can07 T3): bồn thay nó, phòng kề trỏ sang bồn."""
    house = _house()
    (whole,) = _added(_planter(400, 435, 200, 500), fake_clock)
    edge = Segment(start=Point(x=2000, y=4050), end=Point(x=3000, y=4050))
    sliver = whole.model_copy(update={"id": "W-00000000000002", "thickness_mm": 100, "centreline": edge})
    rooms = tuple(room.model_copy(update={"wall_ids": (house.walls[0].id, sliver.id)}) for room in house.rooms)
    layer = house.model_copy(update={"walls": (*house.walls, sliver), "rooms": rooms})
    page = PageRaster(gray=_planter(400, 435, 200, 500), walls=np.zeros((800, 800), np.bool_))
    built = add_planters(layer, page, scaling=Scaling(10.0, 10.0), level_id=LEVEL_ID, clock=fake_clock)
    first, second = built.walls
    assert first == house.walls[0]
    assert second.centreline == whole.centreline
    assert built.rooms[0].wall_ids == (first.id, second.id)
