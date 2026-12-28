"""Góc bo hai cung đồng tâm nét đậm (`round_corners`, KHUNG-02): đúng tâm, bề dày, cạnh thẳng, thứ không phải góc bo."""

import math
from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.round_corners import _Corner, _walls, round_corners, tie_ends
from packages.domain.spatial.arc import arc_points
from packages.ml_contracts.artifacts import PointPx, WallPx

MM: Final = 12.7
RADIUS: Final = 200
THICK: Final = 24
"""Bề dày phủ bì 300 mm; mặt ngoài đi qua x = 700, y = 700, tâm cung (500, 500)."""


def _wall(x0: float, y0: float, x1: float, y1: float, thick: float) -> WallPx:
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=thick, confidence=1.0)


HOUSE: Final = (_wall(100, 100, 100, 800, 17), _wall(100, 100, 800, 100, 17))
"""Hai tường nhà dài quanh trang: góc nào không chạy về nhà thì không phải lan can."""


def _rounded(radii: tuple[int, ...] = (RADIUS, RADIUS - THICK), pen: int = 4) -> NDArray[np.bool_]:
    """Hai cạnh dài 300 px nối bằng cung ở góc dưới phải, vẽ cho từng bán kính mặt."""
    page = np.zeros((900, 900), np.uint8)
    for radius in radii:
        cv2.ellipse(page, (500, 500), (radius, radius), 0, 0, 90, 1, pen)
        cv2.line(page, (200, 500 + radius), (500, 500 + radius), 1, pen)
        cv2.line(page, (500 + radius, 200), (500 + radius, 500), 1, pen)
    return np.asarray(page > 0)


@pytest.mark.parametrize(
    "flip", [(1, 1), (-1, 1), (1, -1), (-1, -1)], ids=["phai_duoi", "trai_duoi", "phai_tren", "trai_tren"]
)
def test_rounded_balcony_becomes_two_legs_and_an_arc(flip: tuple[int, int]) -> None:
    """Bốn chiều quay của góc: một cung lồi ra ngoài và hai cạnh thẳng tới hết cặp nét."""
    ink = np.ascontiguousarray(_rounded()[:: flip[1], :: flip[0]])
    _, (first, arc, last) = round_corners(ink, HOUSE, MM)
    mid = RADIUS - THICK / 2
    centre = [500 if side > 0 else 399 for side in flip]
    apex = arc_points((arc.start.x, arc.start.y), (arc.end.x, arc.end.y), arc.sagitta_px)
    bulge = mid * math.sqrt(0.5)
    assert apex[len(apex) // 2] == pytest.approx((centre[0] + flip[0] * bulge, centre[1] + flip[1] * bulge), abs=3)
    assert (arc.start.x, arc.start.y) == pytest.approx((centre[0], centre[1] + flip[1] * mid), abs=3)
    assert (arc.end.x, arc.end.y) == pytest.approx((centre[0] + flip[0] * mid, centre[1]), abs=3)
    assert [math.dist((w.start.x, w.start.y), (w.end.x, w.end.y)) for w in (first, last)] == pytest.approx(
        [300] * 2, abs=5
    )
    assert {round(w.thickness_px) for w in (first, arc, last)} <= {THICK - 1, THICK, THICK + 1}


def test_model_scraps_inside_the_corner_are_replaced_and_the_rest_kept() -> None:
    """Mảnh vụn mô hình bám trên một mặt lan can bị thay; tường nhà ở chỗ khác giữ nguyên."""
    scrap = _wall(300, 699, 420, 699, 4)
    kept, corners = round_corners(_rounded(), (*HOUSE, scrap), MM)
    assert (kept, len(corners)) == ([*HOUSE], 3)


@pytest.mark.parametrize(
    ("radii", "pen"),
    [((RADIUS,), 4), ((RADIUS, RADIUS - THICK), 1), ((RADIUS, RADIUS - 60), 4)],
    ids=["mot_cung", "net_manh", "hai_cung_xa_nhau"],
)
def test_other_arcs_are_not_walls(radii: tuple[int, ...], pen: int) -> None:
    """Một nét cong, cặp nét bút mảnh hay hai cung cách 760 mm không phải tường."""
    assert round_corners(_rounded(radii, pen), HOUSE, MM) == ([*HOUSE], [])


def test_square_corner_gives_no_arc() -> None:
    """Góc vuông thường của lan can: không có cung nào giữa hai nét."""
    ink = np.zeros((900, 900), np.bool_)
    for at in (676, 699):
        ink[at : at + 4, 200 : at + 4] = True
        ink[200 : at + 4, at : at + 4] = True
    assert round_corners(ink, HOUSE, MM) == ([*HOUSE], [])


def _turned() -> NDArray[np.bool_]:
    """`_rounded` mà cạnh đứng rẽ vuông góc sang trái ở hàng 200 (bồn cây chạy về tường nhà)."""
    page = _rounded().astype(np.uint8)
    outer, inner = 500 + RADIUS, 500 + RADIUS - THICK
    cv2.line(page, (500, 200), (outer, 200), 1, 4)
    cv2.line(page, (500, 200 + THICK), (inner, 200 + THICK), 1, 4)
    page[195 : 200 + THICK - 2, inner - 2 : inner + 3] = 0
    page[195:203, 500 : outer + 2] = 1
    return np.asarray(page > 0)


def test_leg_turning_square_to_the_house_is_followed() -> None:
    """Cạnh đứng rẽ vuông góc vào phía nhà → thêm khúc rẽ, hai tim gặp nhau."""
    _, (*_, upright, turned) = round_corners(_turned(), HOUSE, MM)
    assert (upright.end.x, upright.end.y) == (turned.start.x, turned.start.y)
    assert (turned.start.x, turned.start.y) == pytest.approx((500 + RADIUS - THICK / 2, 200 + THICK / 2), abs=4)
    assert (turned.end.x, turned.end.y) == pytest.approx((500, 200 + THICK / 2), abs=4)


@pytest.mark.parametrize("gap", [0, 40], ids=["cham_mat_tuong", "khong_cham"])
def test_leg_end_reaches_the_axis_of_the_wall_it_touches(gap: int) -> None:
    """Hai cạnh hết ở mặt tường nhà → dời vào tim tường; tường cách xa thì đầu cạnh giữ ở chỗ hết nét."""
    left, top = _wall(191 - gap, 300, 191 - gap, 760, 18), _wall(600, 191 - gap, 760, 191 - gap, 18)
    kept, corners = round_corners(_rounded(), (left, top), MM)
    first, _, last = tie_ends(corners, kept)
    ends = (first.start.x, last.end.y)
    assert ends == ((191, 191) if gap == 0 else pytest.approx((199, 199), abs=3))


def test_leg_continuing_a_wall_takes_its_axis_and_the_arc_follows() -> None:
    """Lan can thường nối tiếp bồn cây dày hơn, lệch tim 4 px → cạnh và đầu cung cùng về tim lan can: vòng vẫn khép."""
    mid = 500 + RADIUS - THICK / 2
    parapet = _wall(20, mid + 4, 198, mid + 4, 17)
    kept, corners = round_corners(_rounded(), (parapet,), MM)
    first, arc, last = tie_ends(corners, kept)
    assert first.start.y == first.end.y == arc.start.y == mid + 4
    assert (first.end, arc.end) == (arc.start, last.start)


def test_rail_between_two_walls_is_tied_at_both_ends() -> None:
    """Lan can thẳng đứng một mình: cả hai đầu tự do, nối đầu này không làm mất chỗ nối của đầu kia."""
    left, right, rail = _wall(100, 100, 100, 500, 18), _wall(400, 100, 400, 500, 18), _wall(110, 495, 391, 495, 6)
    (tied,) = tie_ends([rail], (left, right))
    assert (tied.start.x, tied.end.x, tied.start.y, tied.end.y) == (100, 400, 495, 495)


def test_lone_rail_takes_the_axis_of_the_wall_it_continues_only_when_asked() -> None:
    """Lan can rời lệch tim 8 px với mẩu tường nối tiếp (tt011): `aligned` thì về cùng tim, không thì giữ chỗ."""
    left, stub, rail = _wall(100, 100, 100, 500, 18), _wall(400, 492, 460, 492, 24), _wall(110, 500, 391, 500, 6)
    (loose,), (tied,) = tie_ends([rail], (left, stub)), tie_ends([rail], (left, stub), aligned=True)
    assert (loose.start.y, loose.end.y) == (500, 500)
    assert (tied.start.x, tied.start.y, tied.end.y) == (100, 492, 492)


@pytest.mark.parametrize("flip", [1, -1], ids=["truoc", "sau"])
@pytest.mark.parametrize("axis", [0, 1], ids=["mep_ngang", "mep_doc"])
def test_corner_cut_by_the_page_edge_is_left_out(axis: int, flip: int) -> None:
    """Trang cắt ngang góc bo ở mép trên, dưới, trái hay phải: tâm cung nằm ngoài trang → bỏ góc, không hỏng cả tầng."""
    cut = _rounded()[510:] if axis == 0 else _rounded()[:, 510:]
    ink = np.ascontiguousarray(np.flip(cut, axis) if flip < 0 else cut)
    walls = (_wall(50, 50, 50, 380, 17), _wall(50, 50, 380, 50, 17))
    assert round_corners(ink, walls, MM) == ([*walls], [])


def test_turn_cut_by_the_page_edge_stays_on_the_page() -> None:
    """Trang cắt mất nửa khúc rẽ: đỉnh rẽ tính ra ngoài trang thì kẹp về mép."""
    _, corners = round_corners(_turned()[225:], (_wall(100, 0, 100, 600, 17), _wall(100, 600, 800, 600, 17)), MM)
    assert min(p.y for wall in corners for p in (wall.start, wall.end)) == 0


def test_arc_inside_a_black_panel_is_not_a_corner() -> None:
    """Hai nét thẳng chạm một mảng tô đen (tờ quảng cáo, bench `f-12`): cung nào trong mảng cũng đủ mực."""
    page = np.zeros((900, 900), np.uint8)
    outer = 500 + RADIUS
    page[380 : outer + 10, 380 : outer + 10] = 1
    page[outer - 10 : outer + 10, :533] = page[:533, outer - 10 : outer + 10] = 0
    page[outer - 2 : outer + 2, 200:530] = page[200:530, outer - 2 : outer + 2] = 1
    assert round_corners(page > 0, HOUSE, MM) == ([*HOUSE], [])


def test_corner_away_from_the_house_is_not_a_rail() -> None:
    """Khung bo góc vẽ rời (khung tên, chú thích) không có cạnh nào chạy về nhà."""
    far = _wall(20, 20, 20, 170, 17)
    assert round_corners(_rounded(), (far,), MM) == ([far], [])


def test_piece_that_shrinks_to_a_point_on_the_page_edge_is_left_out() -> None:
    """Cạnh góc bo nằm trọn ngoài mép trang co về một điểm sau khi kẹp (NO-1155): không thành tường dài 0."""
    near = np.zeros((60, 60), np.bool_)
    built = _walls(_Corner(x=30.0, y=30.0, right=1, down=1, radius=53.0, thick=6.0), near, 5.0)
    assert built
    assert all((w.start.x, w.start.y) != (w.end.x, w.end.y) for w in built)
