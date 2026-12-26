"""Đọc bù tường mảnh từ cặp nét đậm (`lost_walls`, KHUNG-01): lan can sót, khúc còn thiếu, thứ không phải tường."""

from typing import Final

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.lost_walls import lost_walls, without_filled
from packages.ml_contracts.artifacts import BoxPx, PointPx, WallPx

MM: Final = 12.7
"""mm/px của tờ A3 1:150 ở 300 dpi; tường nhà vẽ dưới đây dày 17 px."""


def _wall(x0: float, y0: float, x1: float, y1: float, thick: float = 17) -> WallPx:
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=thick, confidence=1.0)


HOUSE: Final = (_wall(100, 100, 700, 100), _wall(100, 100, 100, 700), _wall(700, 100, 700, 700))


def _page() -> NDArray[np.bool_]:
    return np.zeros((900, 900), np.bool_)


def _pair(ink: NDArray[np.bool_], y: int, x0: int, x1: int, thick: int = 9) -> None:
    """Tường mảnh ngang: hai nét đậm 3 px, phủ bì `thick` px, từ hàng `y`."""
    ink[y : y + 3, x0:x1] = True
    ink[y + thick - 3 : y + thick, x0:x1] = True


@pytest.mark.parametrize("vertical", [False, True], ids=["ngang", "doc"])
def test_railing_the_model_missed_is_read_from_its_two_strokes(vertical: bool) -> None:
    """Lan can 114 mm đứng rời, không chạm tường nào → một tường đúng tim, đúng bề dày."""
    ink = _page()
    _pair(ink, 500, 200, 500)
    ink = ink.T if vertical else ink
    (wall,) = lost_walls(ink, ink, HOUSE, (), MM)
    ends = [(wall.start.x, wall.start.y), (wall.end.x, wall.end.y)]
    assert ends == ([(504.5, 200), (504.5, 500)] if vertical else [(200, 504.5), (500, 504.5)])
    assert (wall.thickness_px, wall.confidence) == (9, 0.5)


def test_only_the_missing_part_is_added() -> None:
    """Mô hình đọc được nửa đầu, hộp cửa giữ một đoạn: chỉ thêm khúc còn trống ≥ 900 mm."""
    ink = _page()
    _pair(ink, 500, 150, 600)
    known = (*HOUSE, _wall(150, 504, 350, 504, 9))
    (wall,) = lost_walls(ink, ink, known, (), MM)
    assert (wall.start.x, wall.end.x) == pytest.approx((350, 600), abs=8)
    assert lost_walls(ink, ink, known, (BoxPx(x_min=400, y_min=490, x_max=560, y_max=520),), MM) == []


def test_solid_bar_needs_a_long_wall_beside_it() -> None:
    """Tờ thu nhỏ hai nét dính thành vệt đặc: chạm tường nhà thì là tường; thước tỉ lệ (rời, cạnh mẩu ngắn) thì bỏ."""
    ink = _page()
    ink[500:509, 110:300] = True
    ink[740:749, 300:400] = True
    scale_bar = _wall(400, 744, 480, 744, 9)
    (wall,) = lost_walls(ink, ink, (*HOUSE, scale_bar), (), MM)
    assert wall.start.y == 504.5


@pytest.mark.parametrize(
    ("second", "why"),
    [
        ((530, 200, 500), "cách 420 mm: mép tủ, bồn cây"),
        ((506, 510, 800), "hai nét không chồng nhau"),
    ],
)
def test_strokes_that_are_not_two_faces_of_a_wall(second: tuple[int, int, int], why: str) -> None:
    """Hai nét đậm không phải hai mặt của một tường mảnh → không thêm gì."""
    ink, (y, x0, x1) = _page(), second
    ink[500:503, 200:500] = True
    ink[y : y + 3, x0:x1] = True
    assert lost_walls(ink, ink, HOUSE, (), MM) == [], why


def test_filled_short_outside_or_wall_less_pages_give_nothing() -> None:
    """Giữa hai nét đặc mực, nét ngắn hơn 900 mm, nằm ngoài khung nhà, hay trang không có tường nào → rỗng."""
    ink = _page()
    _pair(ink, 300, 200, 500, 13)
    ink[303:310, 200:500] = np.arange(300) % 4 > 0  # 75 % mực giữa hai mặt: mảng tô, không phải cặp nét
    _pair(ink, 600, 200, 260)
    _pair(ink, 850, 200, 500)
    assert lost_walls(ink, ink, HOUSE, (), MM) == []
    assert lost_walls(ink, ink, (), (), MM) == []


def test_three_strokes_pair_once_from_the_top() -> None:
    """Ba nét cách đều: hai nét trên thành một tường, nét thứ ba không ghép lại với nét đã dùng."""
    ink = _page()
    for y in (500, 508, 516):
        ink[y : y + 3, 200:500] = True
    (wall,) = lost_walls(ink, ink, HOUSE, (), MM)
    assert wall.start.y == 505.5


def test_railing_whose_outer_face_runs_on_along_the_house_wall() -> None:
    """Lan can hông sân phơi (moi3): mặt ngoài liền một nét với mặt ngoài tường nhà; mẩu vụn 2 px không che lan can."""
    ink = _page()
    ink[200:500, 100:103] = True
    ink[100:500, 109:112] = True
    house = (_wall(103.5, 100, 103.5, 200), _wall(103.5, 100, 700, 100), _wall(700, 100, 700, 700))
    scrap = _wall(101, 300, 101, 313, 2)
    (wall,) = lost_walls(ink, ink, (*house, scrap), (), MM)
    assert (wall.start.x, wall.thickness_px) == (106, 12)
    assert (wall.start.y, wall.end.y) == pytest.approx((200, 500), abs=16)


def test_black_column_split_by_a_wall_is_not_a_railing() -> None:
    """Cột đen 0,9 x 0,45 m bị thân tường cắt ngang (can04): hai nửa còn lại không phải vệt tường đặc."""
    ink = _page()
    ink[482:518, 110:190] = True
    assert lost_walls(ink, ink, (*HOUSE, _wall(100, 500, 700, 500)), (), MM) == []


@pytest.mark.parametrize(("heavy", "count"), [(True, 1), (False, 0)], ids=["mat-ngoai-dam", "hai-mat-manh"])
def test_inner_face_may_be_a_finer_stroke(heavy: bool, count: int) -> None:
    """Lan can 60 mm vẽ mặt trong mảnh hơn một cỡ bút; cả hai mặt đều mảnh là tay vịn, đồ đạc."""
    fine = _page()
    _pair(fine, 500, 200, 500)
    solid = fine.copy()
    solid[506:509] = False
    if not heavy:
        solid[:] = False
    assert len(lost_walls(solid, fine, HOUSE, (), MM)) == count


def test_one_long_outer_face_serves_two_railing_runs() -> None:
    """Mặt ngoài vẽ liền suốt, mặt trong đứt ở trụ giữa: hai khúc lan can."""
    ink = _page()
    ink[500:503, 150:650] = True
    ink[506:509, 150:350] = True
    ink[506:509, 420:650] = True
    found = lost_walls(ink, ink, HOUSE, (), MM)
    assert sorted((wall.start.x, wall.end.x) for wall in found) == [(150, 350), (420, 650)]


def test_planter_the_model_filled_in_becomes_its_two_rims() -> None:
    """Bồn cây bị mô hình tô đặc thành tường 560 mm: hai thành thật được đọc, mảng dày bị bỏ; một thành thì giữ mảng."""
    ink = _page()
    _pair(ink, 500, 150, 400)
    _pair(ink, 536, 150, 400)
    filled = _wall(150, 522, 400, 522, 44)
    found = lost_walls(ink, ink, (*HOUSE, filled), (), MM)
    assert [w.start.y for w in found] == [504.5, 540.5]
    assert without_filled((*HOUSE, filled), found, MM) == list(HOUSE)
    assert without_filled((*HOUSE, filled), found[:1], MM) == [*HOUSE, filled]


def test_only_straight_filled_blocks_are_dropped() -> None:
    """Tường mảnh, tường chéo không phải mảng tô đặc."""
    slanted = _wall(150, 500, 400, 560, 44)
    rims = [_wall(150, 504, 400, 504, 9), _wall(150, 540, 400, 540, 9)]
    assert without_filled((slanted, rims[0]), (*rims, slanted), MM) == [slanted, rims[0]]


def test_solid_pier_stays_a_wall_already_read() -> None:
    """Trụ đen 560 mm (can04 T1) là tường thật: lan can nối vào nó dừng ở mặt trụ, không chạy xuyên qua."""
    ink = _page()
    _pair(ink, 518, 150, 400)
    pier = _wall(300, 522, 400, 522, 44)
    ink[500:544, 300:401] = True
    (rail,) = lost_walls(ink, ink, (*HOUSE, pier), (), MM)
    assert rail.end.x <= 302


@pytest.mark.parametrize("vertical", [False, True], ids=["ngang", "doc"])
def test_short_side_of_a_balcony_joins_the_house_and_its_front_rail(vertical: bool) -> None:
    """Hông ban công 0,6 m (moi4): ngắn hơn lan can thường, nhưng hai đầu chạm tường nhà và lan can trước."""
    ink = _page()
    ink[709:757, 400:403] = True
    ink[709:757, 406:409] = True
    front = _wall(300, 760, 700, 760, 9)
    house = (*HOUSE, _wall(100, 700, 700, 700))
    walls: tuple[WallPx, ...] = (*house, front)
    if vertical:
        ink = ink.T
        walls = tuple(_wall(w.start.y, w.start.x, w.end.y, w.end.x, w.thickness_px) for w in walls)
    (side,) = lost_walls(ink, ink, walls, (), MM)
    ends = [(side.start.x, side.start.y), (side.end.x, side.end.y)]
    middle = sorted(point[0 if not vertical else 1] for point in ends)
    assert middle == pytest.approx([404.5, 404.5], abs=2)
    loose = tuple(w for w in walls if w.thickness_px != 9)
    assert lost_walls(ink, ink, loose, (), MM) == []
