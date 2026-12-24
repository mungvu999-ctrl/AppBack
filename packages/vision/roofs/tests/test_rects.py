"""Đường bao phòng → đường bao mái → chữ nhật mái (NHA-02)."""

import math

import pytest
import shapely

from packages.domain.spatial.roof_build import RoofRect, RoofRects
from packages.vision.roofs import rects as module
from packages.vision.roofs.rects import (
    XY,
    WallLine,
    inside_frame,
    lower_excess_mm,
    lower_outline,
    mansard_band_mm,
    open_rects,
    roof_outline,
    roof_rects,
    walled_outline,
)

RECT: list[XY] = [(0, 0), (10000, 0), (10000, 6000), (0, 6000)]
L_SHAPE: list[XY] = [(0, 0), (10000, 0), (10000, 4000), (4000, 4000), (4000, 9000), (0, 9000)]
T_SHAPE: list[XY] = [
    (0, 0),
    (12000, 0),
    (12000, 4000),
    (8000, 4000),
    (8000, 10000),
    (4000, 10000),
    (4000, 4000),
    (0, 4000),
]
U_SHAPE: list[XY] = [
    (0, 0),
    (12000, 0),
    (12000, 9000),
    (8000, 9000),
    (8000, 4000),
    (4000, 4000),
    (4000, 9000),
    (0, 9000),
]
ONE_RECT = RoofRects(0.0, (RoofRect(5000.0, 3000.0, 10000.0, 6000.0),))


def walls_along(outline: list[XY], skip: tuple[int, ...] = ()) -> list[WallLine]:
    """Tường dày 200 mm dọc mọi cạnh của `outline`, trừ các cạnh có số trong `skip`."""
    edges = zip(outline, [*outline[1:], outline[0]], strict=True)
    return [(a, b, 200.0) for i, (a, b) in enumerate(edges) if i not in skip]


def test_walled_outline_survives_an_open_doorway() -> None:
    """Tường bao hở một ô cửa 1 m: đường bao vẫn bám tường → như `roof_outline`, không mất mái."""
    walls = [*walls_along(RECT, skip=(0,)), ((0, 0), (4500, 0), 200.0), ((5500, 0), (10000, 0), 200.0)]
    assert walled_outline([RECT], 100, walls) == roof_outline([RECT], 100)


def test_walled_outline_drops_a_room_spilling_outdoors() -> None:
    """Lô gia không lan can bị đọc thành phòng tràn ra sân: bỏ phòng đó, mái chỉ phủ phần nhà có tường."""
    spill: list[XY] = [(10000, 0), (16000, 0), (16000, 5000), (10000, 5000)]
    assert walled_outline([RECT, spill], 100, walls_along(RECT)) == roof_outline([RECT], 100)


@pytest.mark.parametrize("skip", [(1,), (0, 1, 2, 3)], ids=["thieu-mot-canh", "khong-tuong"])
def test_walled_outline_refuses_an_outline_off_the_walls(skip: tuple[int, ...]) -> None:
    """Thiếu cả một cạnh tường, hay không cạnh nào có tường → `unwalled`, mời người dùng vẽ tay."""
    assert walled_outline([RECT], 100, walls_along(RECT, skip)) == "unwalled"


def test_walled_outline_passes_on_refusals_of_the_outline() -> None:
    """Không phòng, hay phòng rời nhau: trả đúng mã của `roof_outline`."""
    far: list[XY] = [(x + 30000, y) for x, y in RECT]
    assert walled_outline([], 100, walls_along(RECT)) == "no_rooms"
    assert walled_outline([RECT, far], 100, [*walls_along(RECT), *walls_along(far)]) == "split"


def turned(outline: list[XY], degrees: float) -> list[XY]:
    """Đường bao quay quanh gốc, ngược chiều kim đồng hồ."""
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x * cos - y * sin, x * sin + y * cos) for x, y in outline]


def room(x0: float, y0: float, x1: float, y1: float) -> list[XY]:
    """Phòng chữ nhật theo mặt trong tường."""
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


# 1. Đường bao phòng → đường bao mái


@pytest.mark.parametrize("gap", [200, 300])  # tường trong dày bằng hoặc hơn tường ngoài
def test_outline_joins_rooms_across_the_wall_between_them(gap: float) -> None:
    """Hai phòng cách nhau một tường: nới nửa bề dày tường ngoài rồi khép khe, ra một chữ nhật."""
    outline = roof_outline([room(0, 0, 4000, 5000), room(4000 + gap, 0, 8000, 5000)], 100)
    assert not isinstance(outline, str)
    assert len(outline) == 4
    assert shapely.Polygon(outline).bounds == pytest.approx((-100, -100, 8100, 5100), abs=1.0)


def test_outline_keeps_an_l_shape() -> None:
    """Ba phòng xếp chữ L: đường bao sáu đỉnh, không bị nắn thành chữ nhật."""
    rooms = [room(0, 0, 4000, 4000), room(4200, 0, 10000, 4000), room(0, 4200, 4000, 9000)]
    outline = roof_outline(rooms, 100)
    assert not isinstance(outline, str)
    assert len(outline) == 6
    assert shapely.Polygon(outline).area == pytest.approx(10200 * 4200 + 4200 * 5000, rel=1e-3)


@pytest.mark.parametrize(
    ("rooms", "reason"),
    [
        ([], "no_rooms"),
        ([[(0, 0), (1000, 0)]], "no_rooms"),  # chưa đủ ba đỉnh
        ([[(0, 0), (1000, 0), (2000, 0)]], "no_rooms"),  # ba đỉnh thẳng hàng: không có diện tích
        ([room(0, 0, 4000, 4000), room(9000, 0, 12000, 4000)], "split"),
        (
            [
                room(0, 0, 9000, 3000),
                room(0, 6000, 9000, 9000),
                room(0, 3200, 3000, 5800),
                room(6000, 3200, 9000, 5800),
            ],
            "hole",  # bốn phòng quanh sân trong
        ),
    ],
)
def test_outline_refuses_what_one_roof_cannot_cover(rooms: list[list[XY]], reason: str) -> None:
    """Không phòng, hai khối rời, có sân trong: không dựng, trả lý do để hỏi người dùng."""
    assert roof_outline(rooms, 100) == reason


def test_outline_keeps_both_lobes_of_a_self_crossing_room() -> None:
    """Phòng tự cắt hình nơ: sửa thành hai múi, không lặng lẽ bỏ mất một nửa diện tích."""
    outline = roof_outline([[(0, 0), (4000, 4000), (4000, 0), (0, 4000)]], 100)
    assert not isinstance(outline, str)
    assert shapely.Polygon(outline).area > 8_000_000


def test_outline_rejects_a_negative_grow() -> None:
    """Nới âm sẽ co đường bao tới rỗng: lỗi của nơi gọi, không phải lý do từ chối."""
    with pytest.raises(ValueError, match="grow_mm"):
        roof_outline([room(0, 0, 4000, 5000)], -1)


# 2. Đường bao mái → chữ nhật


@pytest.mark.parametrize(
    "outline",
    [
        L_SHAPE[::-1],  # thuận chiều kim đồng hồ
        [*L_SHAPE, L_SHAPE[0]],  # vòng khép: điểm đầu lặp ở cuối
        [L_SHAPE[0], *L_SHAPE],  # điểm lặp liền nhau
        [(0, 0), (5000, 0), *L_SHAPE[1:]],  # điểm thẳng hàng trên cạnh
    ],
)
def test_ring_spelling_does_not_change_the_rects(outline: list[XY]) -> None:
    """Chiều vòng, điểm lặp, điểm thẳng hàng: cùng một hình thì cùng các chữ nhật."""
    assert roof_rects(outline) == roof_rects(L_SHAPE)


def test_grid_lines_do_not_chain_past_the_snap_distance() -> None:
    """Gom theo đầu nhóm: 0, 90, 180 không dính thành một đường lệch 90 mm."""
    assert module._lines([180, 0, 5000, 90]) == [45.0, 180.0, 5000.0]


def test_rectangle_is_one_rect() -> None:
    """Chữ nhật → một mặt, trục chính dọc cạnh dài."""
    assert roof_rects(RECT) == ONE_RECT


def test_tall_rectangle_puts_the_main_axis_on_the_long_side() -> None:
    """Chữ nhật đứng: khung trục chính quay 90° để cạnh dọc trục vẫn là cạnh dài."""
    assert roof_rects(room(0, 0, 6000, 10000)) == RoofRects(-90.0, (RoofRect(3000.0, 5000.0, 10000.0, 6000.0),))


def test_near_rectangle_is_one_rect() -> None:
    """Khuyết góc 1,7 % (>= 0,96 diện tích khung bao, ngưỡng công cụ mái của Pascal): vẫn một mặt phủ cả khung."""
    notched: list[XY] = [(0, 0), (10000, 0), (10000, 5000), (9000, 5000), (9000, 6000), (0, 6000)]
    assert roof_rects(notched) == ONE_RECT


@pytest.mark.parametrize(
    ("outline", "expected"),
    [
        (L_SHAPE, (RoofRect(5000.0, 2000.0, 10000.0, 4000.0), RoofRect(2000.0, 4500.0, 4000.0, 9000.0))),
        (T_SHAPE, (RoofRect(6000.0, 2000.0, 12000.0, 4000.0), RoofRect(6000.0, 5000.0, 4000.0, 10000.0))),
        (
            U_SHAPE,
            (
                RoofRect(6000.0, 2000.0, 12000.0, 4000.0),
                RoofRect(2000.0, 4500.0, 4000.0, 9000.0),
                RoofRect(10000.0, 4500.0, 4000.0, 9000.0),
            ),
        ),
    ],
)
def test_orthogonal_shapes_become_maximal_rectangles(outline: list[XY], expected: tuple[RoofRect, ...]) -> None:
    """L/T/U: mỗi cánh là chữ nhật cực đại xuyên hết thân (Pascal chỉ cắt mặt nhỏ trong ruột mặt lớn); lớn trước."""
    assert roof_rects(outline) == RoofRects(0.0, expected)


def test_turned_l_shape_keeps_one_frame() -> None:
    """Chữ L quay 30°: cả mái chung một góc trục chính, tâm chữ nhật trả về hệ mặt bằng."""
    found = roof_rects(turned(L_SHAPE, 30.0))
    assert isinstance(found, RoofRects)
    assert found.angle_deg == pytest.approx(30.0)
    (body_x, body_y), (wing_x, wing_y) = turned([(5000, 2000), (2000, 4500)], 30.0)
    body, wing = found.rects
    assert (body.cx_mm, body.cy_mm, body.along_mm, body.across_mm) == pytest.approx(
        (body_x, body_y, 10000, 4000), abs=0.01
    )
    assert (wing.cx_mm, wing.cy_mm, wing.along_mm, wing.across_mm) == pytest.approx(
        (wing_x, wing_y, 4000, 9000), abs=0.01
    )


def test_jitter_is_snapped_to_one_line() -> None:
    """Cạnh lệch vài mm (làm tròn toạ độ phòng) không đẻ thêm mặt mái gần trùng."""
    jittered: list[XY] = [
        (0, 0),
        (6000, 0),
        (6000, 5),
        (10000, 5),
        (10000, 4000),
        (4000, 4000),
        (4000, 9000),
        (0, 9000),
    ]
    found = roof_rects(jittered)
    assert isinstance(found, RoofRects)
    sizes = [size for rect in found.rects for size in (rect.along_mm, rect.across_mm)]
    assert sizes == pytest.approx([10000, 3997.5, 4000, 8997.5])


def _inner_step(step: float) -> list[XY]:
    """Chữ L của `L_SHAPE` có bậc `step` mm ở góc trong (4000, 4000)."""
    return [(0, 0), (10000, 0), (10000, 4000), (4000 + step, 4000), (4000 + step, 4000 + step), (4000, 4000 + step),
            (4000, 9000), (0, 9000)]  # fmt: skip


@pytest.mark.parametrize("step", [150, 200, 300])
def test_inner_corner_step_adds_no_face(step: float) -> None:
    """NO-760: bậc 100-300 mm ở góc trong không đẻ mặt mái thứ ba gần trùng thân; mái y như chữ L không bậc."""
    assert roof_rects(_inner_step(step)) == roof_rects(L_SHAPE)


@pytest.mark.parametrize(
    ("outline", "faces"),
    [
        (_inner_step(400), 3),  # bậc 400 mm: quá `_STEP_MM`, giữ
        ([(0, 0), (10000, 0), (10000, 6000), (6000, 6000), (6000, 7200), (3000, 7200), (3000, 6000), (0, 6000)], 2),
        # dải 300 mm dọc nửa cạnh: thò đúng `_STEP_MM` nhưng bỏ đi thì hở 4,8 % (> 2 %), giữ
        ([(0, 0), (10000, 0), (10000, 3000), (5000, 3000), (5000, 3300), (0, 3300)], 2),
    ],
)
def test_real_wings_keep_their_face(outline: list[XY], faces: int) -> None:
    """Mấu sâu 1,2 m, bậc quá ngưỡng, hay dải mà bỏ đi thì phủ thiếu quá mức: vẫn là một mặt mái riêng."""
    found = roof_rects(outline)
    assert isinstance(found, RoofRects)
    assert len(found.rects) == faces


def test_small_bump_is_left_uncovered() -> None:
    """Mấu chéo nhỏ (0,8 % diện tích): bỏ, mái vẫn dựng trên thân chữ nhật."""
    bumped: list[XY] = [(0, 0), (10000, 0), (10000, 6000), (5500, 6000), (5000, 7000), (4500, 6000), (0, 6000)]
    assert roof_rects(bumped) == ONE_RECT


@pytest.mark.parametrize(
    "outline",
    [
        [(0, 0), (10000, 0)],  # chưa thành đa giác
        [(0, 0), (10000, 6000), (10000, 0), (0, 6000)],  # tự cắt
        [(0, 0), (10000, 0), (0, 10000)],  # tam giác: chữ nhật nào cũng phủ thiếu
        [(0, 0), (10000, 0), (10000, 6000), (6000, 6000), (5000, 8000), (4000, 6000), (0, 6000)],  # mấu chéo 3,2 %
        [  # bốn khe hẹp 90 mm bị nắn mất: mái phủ thừa 2,1 %
            (0, 0),
            *[point for x in (5000, 6000, 7000, 8000) for point in ((x, 0), (x, 3500), (x + 90, 3500), (x + 90, 0))],
            (10000, 0),
            (10000, 4000),
            (4000, 4000),
            (4000, 9000),
            (0, 9000),
        ],
        [  # M-08: hai khối 10 m nối bằng cổ dày 80 mm; lưới nuốt cổ, hai chữ nhật rời nhau dù phủ thiếu chỉ 0,5 %
            (0, 0),
            (22000, 0),
            (22000, 10000),
            (12000, 10000),
            (12000, 80),
            (10000, 80),
            (10000, 10000),
            (0, 10000),
        ],
    ],
)
def test_shapes_rectangles_cannot_cover_are_refused(outline: list[XY]) -> None:
    """Phủ thiếu hoặc thừa quá 2 % diện tích, hoặc các mặt không liền một khối → `poor_fit` ("hãy vẽ tay")."""
    assert roof_rects(outline) == "poor_fit"


def test_staircase_outline_is_too_complex() -> None:
    """Đường bao bậc thang tám bậc: quá nhiều đường lưới, không thử ghép chữ nhật."""
    steps = [point for i in range(8) for point in ((10000 - 1000 * i, 1000 * i), (10000 - 1000 * i, 1000 * (i + 1)))]
    assert roof_rects([(0, 0), *steps, (0, 8000)]) == "complex"


def test_outline_with_too_many_vertices_is_too_complex() -> None:
    """Merge-review PR 121: quá 500 đỉnh thì từ chối ngay, trước phép tìm trục chính (bậc hai theo số đỉnh).

    Đỉnh thừa nằm thẳng hàng trên cạnh đáy của chữ nhật: đủ 500 đỉnh vẫn ra một mặt, 501 đỉnh thì `complex`.
    """
    along = [(10000 * i / 497, 0.0) for i in range(498)]
    assert roof_rects([*along, (10000, 6000), (0, 6000)]) == ONE_RECT
    assert roof_rects([*along, (10000, 3000), (10000, 6000), (0, 6000)]) == "complex"


def test_more_faces_than_one_roof_holds_is_too_complex(monkeypatch: pytest.MonkeyPatch) -> None:
    """Số chữ nhật vượt trần mặt mái của một `Roof` (32) → từ chối; hạ trần để kiểm bằng chữ L."""
    monkeypatch.setattr(module, "_MAX_RECTS", 1)
    assert roof_rects(L_SHAPE) == "complex"


# ---------------------------------------------------------------- mái tầng thấp (NHA-12)
def _box(x0: int, y0: int, x1: int, y1: int) -> list[XY]:
    """Một phòng chữ nhật theo hai góc đối nhau (mm)."""
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _bounds(outline: tuple[XY, ...] | str | None) -> tuple[float, ...]:
    """Khung bao của đường bao mái tầng thấp (test chỉ gọi khi có đường bao)."""
    assert isinstance(outline, tuple)
    return tuple(shapely.Polygon(outline).bounds)


def test_lower_outline_is_the_part_the_upper_floor_leaves_uncovered() -> None:
    """Tầng dưới 8 x 9 m, tầng trên 8 x 6 m cùng gốc: mái tầng thấp phủ dải 3 m phía sau, nới nửa bề dày tường."""
    outline = lower_outline([_box(0, 0, 8000, 9000)], 100, [_box(0, 0, 8000, 6000)], 100, (0, 0), 1500)
    assert _bounds(outline) == pytest.approx((-100, 6100, 8100, 9100))


def test_lower_outline_applies_the_stacking_shift() -> None:
    """Quy ước "dưới = trên + dịch": tầng trên vẽ ở y 0..6000 dời (0, 3000) phủ y 3000..9000, hở dải phía trước."""
    outline = lower_outline([_box(0, 0, 8000, 9000)], 100, [_box(0, 0, 8000, 6000)], 100, (0, 3000), 1500)
    assert _bounds(outline) == pytest.approx((-100, -100, 8100, 2900))


def test_lower_outline_takes_every_upper_room_as_cover() -> None:
    """Ban công tầng trên nằm trên tầng dưới cũng là sàn che: không còn phần nào hở."""
    upper = [_box(0, 0, 8000, 6000), _box(0, 6000, 8000, 9000)]
    assert lower_outline([_box(0, 0, 8000, 9000)], 100, upper, 100, (0, 0), 1500) is None


@pytest.mark.parametrize(
    ("lower", "upper"),
    [
        ([_box(0, 0, 8000, 7000)], [_box(0, 0, 8000, 6000)]),  # dải hở 1 m < 1,5 m (M-14)
        ([_box(0, 0, 8000, 6000)], [_box(0, 0, 8000, 6000)]),  # chồng khít
        ([_box(0, 0, 8000, 6000)], [_box(-1000, -1000, 9000, 8000)]),  # tầng trên nhô ra mọi phía
    ],
)
def test_lower_outline_is_none_when_no_part_is_deep_enough(lower: list[list[XY]], upper: list[list[XY]]) -> None:
    """Không phần hở nào rộng quá 1,5 m → không có mái tầng thấp."""
    assert lower_outline(lower, 100, upper, 100, (0, 0), 1500) is None


@pytest.mark.parametrize(
    ("upper", "expected"),
    [
        ([_box(0, 3000, 8000, 7000)], "split"),  # hở trước và sau: hai mái
        ([_box(3000, 3000, 9000, 9000)], "hole"),  # tầng trên nằm giữa, cách mép mọi phía 3 m
        ([], "no_rooms"),
    ],
)
def test_lower_outline_refuses_what_one_roof_cannot_cover(upper: list[list[XY]], expected: str) -> None:
    """Phần hở rời nhiều khối, có lỗ, hay tầng trên không có phòng → mã từ chối, không đoán."""
    lower = [_box(0, 0, 8000, 10000)] if expected == "split" else [_box(0, 0, 12000, 12000)]
    assert lower_outline(lower, 100, upper, 100, (0, 0), 1500) == expected
    assert lower_outline([], 100, [_box(0, 0, 1, 1)], 100, (0, 0), 1500) == "no_rooms"


@pytest.mark.parametrize(("depth", "built"), [(1500, False), (1501, True)])
def test_lower_outline_keeps_only_strips_deeper_than_the_m14_threshold(depth: int, built: bool) -> None:
    """Biên M-14: dải hở đúng 1 500 mm bị bỏ, 1 501 mm thành mái (nới 100 mm hai bên nên phòng dài hơn đúng `depth`)."""
    outline = lower_outline([_box(0, 0, 8000, 6000 + depth)], 100, [_box(0, 0, 8000, 6000)], 100, (0, 0), 1500)
    if built:
        assert _bounds(outline) == pytest.approx((-100, 6100, 8100, 6100 + depth))
    else:
        assert outline is None


def test_lower_excess_compares_bounding_boxes_without_a_shift() -> None:
    """Gợi ý M-14 khi độ dời chưa tin: cạnh khung bao tầng dưới dài hơn tầng trên bao nhiêu (lấy trục chênh nhất)."""
    assert lower_excess_mm([_box(0, 0, 8000, 9000)], [_box(500, 0, 8500, 6000)]) == 3000
    assert lower_excess_mm([_box(0, 0, 8000, 6000)], [_box(0, 0, 9000, 7000)]) == -1000
    assert lower_excess_mm([], [_box(0, 0, 8000, 6000)]) is None
    assert lower_excess_mm([_box(0, 0, 8000, 6000)], []) is None


def _dense_room(x0: int) -> list[XY]:
    """Phòng 4 x 5 m bắt đầu ở `x0` mang đúng 1 000 đỉnh: 996 đỉnh thừa thẳng hàng trên cạnh đáy."""
    along = [(x0 + 4000 * i / 997, 0.0) for i in range(998)]
    return [*along, (x0 + 4000, 5000), (x0, 5000)]


def test_footprint_refuses_rooms_with_too_many_vertices_before_any_shapely_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NO-610: tổng số đỉnh mọi phòng quá 5 000 → `complex` cho mái chính và mái tầng thấp, không gợi ý M-14; đúng trần
    vẫn dựng. Quá trần thì shapely không được gọi (kiểm trước mọi phép tính: tác vụ ráp đang giữ khoá)."""
    rooms = [_dense_room(4200 * k) for k in range(5)]  # năm phòng cách nhau một tường 200 mm
    assert sum(map(len, rooms)) == 5000
    assert _bounds(roof_outline(rooms, 100)) == pytest.approx((-100, -100, 20900, 5100), abs=1.0)
    over = [*rooms, _box(0, 5200, 4000, 6000)]
    calls: list[object] = []
    monkeypatch.setattr(shapely, "make_valid", calls.append)
    assert roof_outline(over, 100) == "complex"
    assert calls == []
    monkeypatch.undo()
    assert lower_outline(over, 100, [_box(0, 0, 8000, 6000)], 100, (0, 0), 1500) == "complex"
    assert lower_outline([_box(0, 0, 8000, 9000)], 100, over, 100, (0, 0), 1500) == "complex"
    assert lower_outline([_box(0, 0, 8000, 9000)], 100, [], 100, (0, 0), 1500) == "no_rooms"
    assert lower_excess_mm(over, [_box(0, 0, 8000, 6000)]) is None


U_ROOMS: list[list[XY]] = [
    [(0, 0), (3000, 0), (3000, 6000), (0, 6000)],
    [(5000, 0), (8000, 0), (8000, 6000), (5000, 6000)],
    [(3000, 3000), (5000, 3000), (5000, 6000), (3000, 6000)],
]
NOTCH: list[XY] = [(3000, 0), (5000, 0), (5000, 3000), (3000, 3000)]


def _turned(points: list[XY], degrees: float) -> list[XY]:
    """Các điểm quay `degrees` quanh gốc."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def test_inside_frame_takes_a_recessed_loggia_only() -> None:
    """Lô gia lõm giữa hai cánh nằm trong khung bao (kể cả nhà xoay 30°); lô gia thò ra ngoài khung thì không; thiếu
    phòng hay phòng suy biến → `False` (NO-994)."""
    assert inside_frame(NOTCH, U_ROOMS)
    assert inside_frame(_turned(NOTCH, 30), [_turned(room, 30) for room in U_ROOMS])
    assert not inside_frame([(3000, -2000), (5000, -2000), (5000, 3000), (3000, 3000)], U_ROOMS)
    assert not inside_frame(NOTCH, [])
    assert not inside_frame(NOTCH[:2], U_ROOMS)


def test_mansard_band_is_the_narrower_half_difference_on_the_upper_axes() -> None:
    """Dải tầng dưới thò ra quanh tầng áp mái (NO-995): nửa phần chênh nhỏ hơn của hai cạnh khung bao, đo theo trục
    chính của tầng trên (nhà xoay 30° vẫn ra đúng); dải hẹp hơn 300 mm hay đường bao suy biến → `None`."""
    lower = room(-900, -1200, 10900, 7200)  # thò 900 ở hai đầu cạnh dài, 1200 ở hai đầu cạnh ngắn
    assert mansard_band_mm(lower, RECT) == pytest.approx(900)
    assert mansard_band_mm(turned(lower, 30), turned(RECT, 30)) == pytest.approx(900)
    assert mansard_band_mm(room(-200, -200, 10200, 6200), RECT) is None  # chỉ chênh bề dày tường
    assert mansard_band_mm(RECT[:2], RECT) is None


def test_open_rects_covers_what_the_blocks_leave_open() -> None:
    """Mái bằng quanh khối dốc (MAI-01): dải hở dựng tấm thẳng trục ở cả hai hướng dài; khối phủ hết, dải hẹp hơn mức
    tối thiểu, và nhà không có phòng → không tấm nào."""
    left: list[XY] = [(-100, -100), (4000, -100), (4000, 6100), (-100, 6100)]
    assert open_rects([RECT], 100, [left], 1000) == [pytest.approx((4000, -100, 10100, 6100), abs=5)]
    top: list[XY] = [(-100, -100), (10100, -100), (10100, 4000), (-100, 4000)]
    assert open_rects([RECT], 100, [top], 1000) == [pytest.approx((-100, 4000, 10100, 6100), abs=5)]
    assert open_rects([RECT], 100, [top], 3000) == []
    assert open_rects([RECT], 100, [left, [(3900, -100), (10100, -100), (10100, 6100), (3900, 6100)]], 1000) == []
    assert open_rects([], 100, [left], 1000) == []


def test_open_rects_skips_a_part_that_is_not_square_to_the_axes() -> None:
    """Phần hở nghiêng 45° so với trục bản vẽ không phủ được bằng tấm thẳng trục nên bỏ, không dựng sai."""
    tilted: list[XY] = [(0, 0), (6000, 6000), (3000, 9000), (-3000, 3000)]
    assert open_rects([tilted], 0, [], 1000) == []
