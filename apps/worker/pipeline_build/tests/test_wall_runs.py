"""Test `wall_runs.merge_wall_runs` (WALL-RUN): khúc thẳng hàng chạm nhau → một tường, một bề dày."""

from typing import Any

from apps.worker.pipeline_build.tests.helpers import build_wrapped
from apps.worker.pipeline_build.wall_runs import merge_wall_runs, open_twin_walls
from packages.domain.spatial import Dimension, Opening, Point, Room, Segment, SpatialLayer, Wall
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, WallPx
from packages.testing.fixtures.clock import FakeClock

_LEVEL = "L-LEVEL00000000001"
_AI: dict[str, Any] = {"confidence": 0.9, "source": "ai", "reviewed": False}

XY = tuple[int, int]


def _wall(index: int, a: XY, b: XY, measured: int, **extra: Any) -> Wall:
    """Tường AI `partition`, bề dày đo `measured`, bậc chuẩn tạm 200 (gộp phải bắt bậc lại)."""
    fields: dict[str, Any] = {
        "id": f"W-WALL{index:010d}",
        "level_id": _LEVEL,
        "centreline": Segment(start=Point(x=a[0], y=a[1]), end=Point(x=b[0], y=b[1])),
        "thickness_mm": 200,
        "detected_thickness_mm": measured,
        "height_mm": 3300,
        "kind": "partition",
        "opening_ids": (),
        **_AI,
    }
    return Wall(**(fields | extra))


def _door(index: int, wall_id: str, offset: int, swing: str = "left") -> Opening:
    """Cửa đi 900 trên `wall_id`, cách đầu tim `offset`."""
    return Opening(
        id=f"D-OPEN{index:012d}",
        wall_id=wall_id,
        kind="door",
        offset_mm=offset,
        width_mm=900,
        height_mm=2100,
        sill_height_mm=0,
        swing=swing,
        **_AI,
    )


def _room(wall_ids: tuple[str, ...]) -> Room:
    """Phòng 12 x 4 m dưới mép trên."""
    outline = (Point(x=0, y=0), Point(x=12000, y=0), Point(x=12000, y=4000), Point(x=0, y=4000))
    return Room(
        id="R-ROOM0000000001",
        level_id=_LEVEL,
        name="phòng",
        usage="other",
        outline=outline,
        area_m2=48.0,
        wall_ids=wall_ids,
        **_AI,
    )


def test_five_pieces_of_one_edge_become_one_wall_with_one_thickness() -> None:
    """Mép trên 5 khúc đo 220/200/150/200/220 → một tường 0-12000, bề dày = trung vị theo độ dài (200)."""
    pieces = [
        ((0, 0), (2000, 0), 220),
        ((2000, 0), (5000, 0), 200),
        ((5000, 0), (7000, 0), 150),
        ((7000, 0), (10000, 0), 200),
        ((10000, 0), (12000, 0), 220),
    ]
    door = _door(1, "W-WALL0000000002", 500)
    walls = tuple(_wall(i, a, b, t, opening_ids=(door.id,) if i == 2 else ()) for i, (a, b, t) in enumerate(pieces))
    dim = Dimension(
        id="M-DIM0000000001",
        level_id=_LEVEL,
        kind="linear",
        reference_ids=(walls[4].id, walls[0].id),
        line=walls[0].centreline,
        value_mm=12000,
        **_AI,
    )
    layer = SpatialLayer(walls=walls, openings=(door,), rooms=(_room(tuple(w.id for w in walls)),), furniture=())
    merged, dims = merge_wall_runs(layer, (dim,))
    assert len(merged.walls) == 1
    wall = merged.walls[0]
    assert (wall.centreline.start, wall.centreline.end) == (Point(x=0, y=0), Point(x=12000, y=0))
    assert (wall.thickness_mm, wall.detected_thickness_mm, wall.opening_ids) == (200, 200, (door.id,))
    assert merged.openings[0].wall_id == wall.id
    assert merged.openings[0].offset_mm == 5500
    assert merged.rooms[0].wall_ids == (wall.id,)
    assert dims[0].reference_ids == (wall.id,)


def test_f22_top_edge_keeps_thick_and_thin_parts_apart() -> None:
    """f-22 mép trên, số đo thật: 400 | 220/150/220 | 400. Trung vị cả cạnh ra 400 phủ 3,9 m tường mỏng → phải tách."""
    pieces = [
        ((2027, 3971), (5852, 3971), 400),
        ((5852, 3971), (6296, 3971), 213),
        ((6296, 3971), (7917, 3971), 142),
        ((7917, 3971), (9728, 3971), 213),
        ((9728, 3971), (14157, 3971), 353),
    ]
    walls = tuple(_wall(i, a, b, t) for i, (a, b, t) in enumerate(pieces))
    merged, _ = merge_wall_runs(SpatialLayer(walls=walls, openings=(), rooms=(), furniture=()))
    assert [(w.centreline.start.x, w.centreline.end.x, w.detected_thickness_mm) for w in merged.walls] == [
        (2027, 6296, 400),  # Vụn 444 mm theo dãy đang gộp.
        (6296, 9728, 213),
        (9728, 14157, 353),
    ]
    assert merged.walls[1].thickness_mm == 220


def test_sliver_at_a_junction_follows_the_run_but_a_real_stub_stays() -> None:
    """Vụn 418 mm đo 227 giữa hai khúc 400 (f-22) → một tường 400; đoạn cột 866 mm đo 356 sau vách 150 → vẫn tách."""
    run = (
        _wall(0, (0, 0), (0, 3676), 498),
        _wall(1, (0, 3676), (0, 4094), 227),
        _wall(2, (0, 4094), (0, 7312), 355),
    )
    merged, _ = merge_wall_runs(SpatialLayer(walls=run, openings=(), rooms=(), furniture=()))
    assert [(w.centreline.end.y, w.thickness_mm) for w in merged.walls] == [(7312, 400)]
    stub = (_wall(0, (0, 0), (6136, 0), 132), _wall(1, (6136, 0), (7002, 0), 356))
    layer = SpatialLayer(walls=stub, openings=(), rooms=(), furniture=())
    assert merge_wall_runs(layer) == (layer, ())


def test_reversed_piece_moves_its_opening_and_flips_the_swing() -> None:
    """Khúc ngược chiều tường gộp: cửa cách đầu khúc 500 → cách đầu tường gộp 10000 - 500 - 900, trái thành phải."""
    long = _wall(0, (0, 0), (6000, 0), 200)
    back = _wall(1, (10000, 0), (6000, 0), 200, opening_ids=("D-OPEN000000000001",))
    door = _door(1, back.id, 500)
    merged, _ = merge_wall_runs(SpatialLayer(walls=(long, back), openings=(door,), rooms=(), furniture=()))
    assert [(o.wall_id, o.offset_mm, o.swing) for o in merged.openings] == [(long.id, 8600, "right")]


def test_narrow_slit_beside_a_door_is_closed() -> None:
    """Trụ cạnh cửa đo hụt 148 mm (can06): hai khúc thành một tường liền, cửa giữ nguyên chỗ trên bản vẽ."""
    door = _door(1, "W-WALL0000000001", 0)
    walls = (
        _wall(0, (0, 0), (4880, 0), 220),
        _wall(1, (5028, 0), (9000, 0), 220, opening_ids=(door.id,)),
    )
    merged, _ = merge_wall_runs(SpatialLayer(walls=walls, openings=(door,), rooms=(), furniture=()))
    assert [(w.centreline.start.x, w.centreline.end.x) for w in merged.walls] == [(0, 9000)]
    assert [(o.wall_id, o.offset_mm) for o in merged.openings] == [(walls[0].id, 5028)]


def test_pieces_that_must_stay_apart() -> None:
    """Không gộp: khác `kind` (tường bao 220 nối vách qua chữ T), khe 500 mm, khúc người vẽ, vuông góc, khúc cong."""
    walls = (
        _wall(0, (0, 0), (3000, 0), 220, kind="envelope"),
        _wall(1, (3000, 0), (6000, 0), 100),
        _wall(2, (6500, 0), (9000, 0), 100),
        _wall(3, (9000, 0), (12000, 0), 100, source="human"),
        _wall(4, (12000, 0), (12000, 3000), 100),
        _wall(5, (12000, 3000), (16000, 3000), 100, curve_offset_mm=300),
        _wall(6, (16000, 3000), (19000, 3000), 100),
    )
    layer = SpatialLayer(walls=walls, openings=(), rooms=(), furniture=())
    assert merge_wall_runs(layer) == (layer, ())


def test_overlapping_and_thin_pieces_take_the_longer_line() -> None:
    """Khúc chồng một phần và lệch tim 40 mm (< ½ bề dày) → một tường trên tim khúc dài, độ tin nhỏ nhất."""
    walls = (_wall(0, (0, 0), (5000, 0), 220), _wall(1, (4995, 40), (6000, 40), 150, confidence=0.5))
    merged, _ = merge_wall_runs(SpatialLayer(walls=walls, openings=(), rooms=(), furniture=()))
    wall = merged.walls[0]
    assert (wall.centreline.start, wall.centreline.end, wall.thickness_mm, wall.confidence) == (
        Point(x=0, y=0),
        Point(x=6000, y=0),
        220,
        0.5,
    )


def test_bent_chain_and_clashing_openings_stay_apart() -> None:
    """Chuỗi khúc lệch dần 80 mm/khúc (khúc cuối cách tim khúc dài 160 > ½ bề dày) → không kéo thẳng; hai khúc chồng
    nhau cùng mang cửa ở cùng chỗ → ô mở đặt lại chồng nhau, không gộp."""
    bent = (
        _wall(0, (0, 0), (4000, 0), 200),
        _wall(1, (4000, 80), (5000, 80), 200),
        _wall(2, (5000, 160), (6000, 160), 200),
    )
    layer = SpatialLayer(walls=bent, openings=(), rooms=(), furniture=())
    assert merge_wall_runs(layer) == (layer, ())
    doors = (_door(1, "W-WALL0000000000", 1000), _door(2, "W-WALL0000000001", 0))
    twins = (
        _wall(0, (0, 0), (3000, 0), 200, opening_ids=(doors[0].id,)),
        _wall(1, (1000, 0), (4000, 0), 200, opening_ids=(doors[1].id,)),
    )
    layer = SpatialLayer(walls=twins, openings=doors, rooms=(), furniture=())
    assert merge_wall_runs(layer) == (layer, ())


def _twins(twin: Wall, *more: Opening) -> SpatialLayer:
    """Tường chủ 0-6000 có cửa 2000-2900, và `twin` chạy cạnh nó."""
    host = _wall(0, (0, 0), (6000, 0), 200, opening_ids=("D-OPEN000000000001",))
    rooms = (_room((host.id, twin.id)),)
    return SpatialLayer(walls=(host, twin), openings=(_door(1, host.id, 2000), *more), rooms=rooms, furniture=())


def test_door_is_opened_through_the_twin_of_its_wall(fake_clock: FakeClock) -> None:
    """Tường thứ hai lệch tim 150, ngược chiều, mang cửa riêng ở 4500-5400: mỗi cửa đục qua tường kia, không dời."""
    own = _door(2, "W-WALL0000000001", 600)
    twin = _wall(1, (6000, 150), (0, 150), 200, opening_ids=(own.id,))
    layer, _ = open_twin_walls(_twins(twin, own), (), fake_clock)
    spans = [(w.centreline.start.x, w.centreline.end.x) for w in layer.walls]
    assert spans == [(0, 4500), (5400, 6000), (6000, 2900), (2000, 0)]
    assert [w.opening_ids for w in layer.walls] == [("D-OPEN000000000001",), (), (own.id,), ()]
    assert [(o.wall_id, o.offset_mm) for o in layer.openings] == [("W-WALL0000000000", 2000), (twin.id, 600)]
    assert layer.rooms[0].wall_ids == tuple(w.id for w in layer.walls)


def test_twin_that_only_covers_the_door_is_dropped(fake_clock: FakeClock) -> None:
    """Tường thứ hai chỉ dài hơn cửa vài phân: bỏ hẳn, phòng và kích thước trỏ sang tường chủ."""
    twin = _wall(1, (1900, 0), (3000, 0), 100)
    ids = (twin.id, "W-WALL0000000000")
    dim = Dimension(
        id="M-DIM0000000001",
        level_id=_LEVEL,
        kind="linear",
        reference_ids=ids,
        line=twin.centreline,
        value_mm=1100,
        **_AI,
    )
    layer, dims = open_twin_walls(_twins(twin), (dim,), fake_clock)
    assert [w.id for w in layer.walls] == ["W-WALL0000000000"]
    assert (layer.rooms[0].wall_ids, dims[0].reference_ids) == (("W-WALL0000000000",), ("W-WALL0000000000",))


def test_walls_that_are_not_twins_stay_whole(fake_clock: FakeClock) -> None:
    """Không đục: tường cách 500, vuông góc, chỉ phủ một góc cửa, người vẽ, hay đã có cửa ở đúng chỗ ấy."""
    own = _door(2, "W-WALL0000000001", 2100)
    for layer in (
        _twins(_wall(1, (0, 500), (6000, 500), 200)),
        _twins(_wall(1, (2400, -3000), (2400, 3000), 200)),
        _twins(_wall(1, (2700, 0), (6000, 0), 200)),
        _twins(_wall(1, (0, 0), (6000, 0), 200, source="human")),
        _twins(_wall(1, (0, 0), (6000, 0), 200, opening_ids=(own.id,)), own),
    ):
        assert open_twin_walls(layer, (), fake_clock) == (layer, ())


def test_built_layer_has_no_wall_across_a_door(fake_clock: FakeClock) -> None:
    """Qua `build_layer`: hai tường cách tim 120 mm, hộp cửa ôm cả hai → tường nào cũng hở ở giữa cửa (tt042)."""

    def wall(y: int) -> WallPx:
        """Tường ngang dày 100 mm ở 10 mm/px."""
        return WallPx(start=PointPx(x=100, y=y), end=PointPx(x=600, y=y), thickness_px=10, confidence=0.9)

    door = DetectionPx(label="door", box=BoxPx(x_min=300, y_min=294, x_max=390, y_max=318), confidence=0.9)
    layer = build_wrapped(
        walls=(wall(300), wall(312)), detections=(door,), width_px=700, height_px=700, clock=fake_clock
    ).layer
    host = layer.openings[0].wall_id
    spans = [sorted((w.centreline.start.x, w.centreline.end.x)) for w in layer.walls if w.id != host]
    assert spans
    assert not any(low < 3450 < high for low, high in spans)
