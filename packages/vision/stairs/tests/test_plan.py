"""Chuỗi dò cho mặt bằng sản phẩm (`plan_stairs`, `erase_texts`, NHA-56): xoá chữ, ngưỡng bậc, bộ lọc."""

from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.stairs import Stairwell, TextBox, erase_texts, plan, plan_stairs

MM: Final = 8.4667
"""mm/px của bản render 300 dpi ở tỉ lệ 1:100."""
PITCH_PX: Final = int(270 / MM)
TREAD_PX: Final = int(1100 / MM)
X0, Y0 = 200, 200


def _stair(n_treads: int) -> NDArray[np.uint8]:
    """Trang trắng 700 x 700 với một vế `n_treads` nét bậc ngang dày 2 px, bước 270 mm."""
    g = np.full((700, 700), 255, np.uint8)
    for k in range(n_treads):
        y = Y0 + k * PITCH_PX
        cv2.line(g, (X0, y), (X0 + TREAD_PX, y), 0, 2)
    return g


def _over_stair(text: str) -> TextBox:
    """Hộp chữ phủ cả vế thang vẽ bởi `_stair(9)`."""
    return TextBox(text, (float(X0), float(Y0), float(X0 + TREAD_PX), float(Y0 + 8 * PITCH_PX)))


def test_plan_stairs__nine_treads_kept() -> None:
    """Vế 9 bậc không chữ → một ô thang giữ lại, hộp ôm các nét bậc."""
    (check,) = plan_stairs(_stair(9), MM)
    assert check.keep
    assert check.well.n_treads == 9
    x0, y0, x1, y1 = check.well.box
    assert x0 <= X0 + 2
    assert x1 >= X0 + TREAD_PX - 2
    assert y0 <= Y0 + 2
    assert y1 >= Y0 + 8 * PITCH_PX - 2


def test_plan_stairs__below_min_treads_dropped() -> None:
    """4 bậc ("steps", phần lớn là nhiễu theo số đo) → không ô nào."""
    assert plan_stairs(_stair(4), MM) == []


def test_plan_stairs__wordy_text_erased_numbers_kept() -> None:
    """Chữ có nghĩa phủ vế bị xoá trước khi dò → mất ô; số bậc trần ("12") không bị xoá → vẫn ra ô."""
    assert plan_stairs(_stair(9), MM, [_over_stair("PHÒNG KHÁCH")]) == []
    assert len(plan_stairs(_stair(9), MM, [_over_stair("12")])) == 1


def test_erase_texts__copies_and_pads() -> None:
    """Ảnh vào không đổi; hộp chữ có nghĩa + lề 50 mm tô trắng; chữ < 3 ký tự giữ nguyên; kẹp ở mép ảnh."""
    gray = np.zeros((100, 100), np.uint8)
    out = erase_texts(gray, [TextBox("KHO", (10.0, 10.0, 20.0, 20.0)), TextBox("A1", (60.0, 60.0, 70.0, 70.0))], 10.0)
    assert not gray.any()
    assert (out[5:25, 5:25] == 255).all()
    assert out[4, 4] == 0
    assert out[25, 25] == 0
    assert not out[60:70, 60:70].any()
    edge = erase_texts(gray, [TextBox("WC 1", (0.0, 0.0, 3.0, 3.0))], 10.0)
    assert (edge[0:8, 0:8] == 255).all()


def _dashed(g: NDArray[np.uint8], first: int, count: int) -> None:
    """Vẽ thêm `count` bậc nét đứt (vạch 9 px, khe 5 px) nối tiếp vế ở `_stair` từ bậc thứ `first`."""
    for k in range(first, first + count):
        y = Y0 + k * PITCH_PX
        for x in range(X0, X0 + TREAD_PX, 14):
            cv2.line(g, (x, y), (min(x + 8, X0 + TREAD_PX), y), 120, 1)


def _tiles(g: NDArray[np.uint8]) -> None:
    """Vẽ 7 nét song song cách 300 mm ở góc trang: mảng ván sàn mà bộ dò đọc thành một vế."""
    for k in range(7):
        y = 40 + k * int(300 / MM)
        cv2.line(g, (450, y), (580, y), 0, 2)


@pytest.mark.parametrize("vertical", [False, True], ids=["bac_ngang", "bac_doc"])
def test_plan_stairs__short_flight_with_dashed_rest_is_kept(vertical: bool) -> None:
    """4 bậc tới nét cắt rồi 6 bậc nét đứt → thang thật; hộp chỉ ôm 4 bậc nét liền (web đọc chân thang từ đó)."""
    g = _stair(4)
    _dashed(g, 4, 6)
    (check,) = plan_stairs(np.ascontiguousarray(g.T) if vertical else g, MM)
    assert check.well.n_treads == 4
    far = check.well.box[2 if vertical else 3]
    assert abs(far - (Y0 + 3 * PITCH_PX)) <= 3


def test_plan_stairs__proven_stair_drops_unproven_patterns() -> None:
    """Có thang chắc chắn thì mảng nét song song không bằng chứng bị bỏ; đứng một mình thì vẫn giữ như cũ."""
    alone = _stair(0)
    _tiles(alone)
    assert len(plan_stairs(alone, MM)) == 1
    both = _stair(6)
    _tiles(both)
    assert len(plan_stairs(both, MM)) == 2
    _dashed(both, 6, 5)
    (check,) = plan_stairs(both, MM)
    assert check.well.box[1] >= Y0 - 3


def test_plan_stairs__slanted_or_edge_flight_has_no_dashed_proof() -> None:
    """Vế xiên, hay vế sát mép trang (không còn hàng nào để nhìn) không có bằng chứng nét đứt và không lỗi."""
    turn = cv2.getRotationMatrix2D((350, 350), 45, 1)
    slanted = np.asarray(cv2.warpAffine(_stair(9), turn, (700, 700), borderValue=255), np.uint8)
    assert all(c.well.angle_deg not in {0.0, 90.0} for c in plan_stairs(slanted, MM))
    assert len(plan_stairs(_stair(9)[Y0 - 4 : Y0 + 8 * PITCH_PX + 5], MM)) == 1


def test_plan_stairs__arrow_gap_joined_on_small_scale_page() -> None:
    """19 mm/px (can05): mũi tên cắt bậc thành khe 9 px = 171 mm, dài hơn `JOIN_MM`, vẫn là một nét bậc."""
    mm, g = 19.0476, np.full((400, 400), 255, np.uint8)
    for k in range(9):
        y = 100 + k * 14
        cv2.line(g, (100, y), (122, y), 0, 1)
        cv2.line(g, (132, y), (158, y), 0, 1)
    (check,) = plan_stairs(g, mm)
    assert check.well.n_treads == 9


def test_plan_stairs__two_flights_around_a_wide_well_are_one_stair() -> None:
    """Giếng thang 0,9 m (anh28): hai vế ngang nhau là một thang; lệch một nửa vế, hay xa 1,7 m, thì là hai ô."""

    def page(dx_mm: float, dy: int) -> NDArray[np.uint8]:
        """Vế 9 bậc ở `_stair` và một vế y hệt cách `dx_mm`, lệch `dy` bậc."""
        g = _stair(9)
        x = X0 + TREAD_PX + int(dx_mm / MM)
        for k in range(dy, 9 + dy):
            y = Y0 + k * PITCH_PX
            cv2.line(g, (x, y), (x + TREAD_PX, y), 0, 2)
        return g

    (one,) = plan_stairs(page(900, 0), MM)
    assert (one.well.n_treads, one.well.n_flights) == (18, 2)
    assert len(plan_stairs(page(900, 4), MM)) == 2
    assert len(plan_stairs(page(1700, 0), MM)) == 2


def test_plan_stairs__numbered_stair_is_proven() -> None:
    """Số bậc liên tiếp trên vế là bằng chứng đủ: mảng nét song song ở góc trang bị bỏ."""
    g = _stair(9)
    _tiles(g)
    at = [Y0 + k * PITCH_PX for k in (1, 2, 3, 4)]
    marks = [TextBox(str(k + 1), (X0 + 5.0, y - 14.0, X0 + 25.0, y - 4.0)) for k, y in enumerate(at)]
    (check,) = plan_stairs(g, MM, marks)
    assert check.well.box[1] >= Y0 - 3


def test_plan_stairs__second_flight_like_the_numbered_one_is_kept() -> None:
    """Hai thang 9 bậc giống nhau, chỉ một thang ghi số bậc: giữ cả hai."""
    left = _stair(9)
    g = np.hstack([left, left])
    at = [Y0 + k * PITCH_PX for k in (1, 2, 3, 4)]
    marks = [TextBox(str(k + 1), (X0 + 5.0, y - 14.0, X0 + 25.0, y - 4.0)) for k, y in enumerate(at)]
    assert [check.well.n_treads for check in plan_stairs(g, MM, marks)] == [9, 9]


FLIGHTS_X: Final = (X0, X0 + 130, X0 + 144, X0 + 274)
"""Mép hai vế rộng 1,1 m và giếng 120 mm giữa chúng."""
LANDING_PX: Final = int(1100 / MM)


def _two_flights(turn: bool = True, landing: int = LANDING_PX) -> NDArray[np.uint8]:
    """Thang hai vế 9 bậc, giếng khép miệng ở hai đầu, chiếu nghỉ phía trên tới mặt tường, có đường đi vòng."""
    g = np.full((900, 700), 255, np.uint8)
    a, b, c, d = FLIGHTS_X
    foot, head = 300 + 8 * PITCH_PX, 300
    for k in range(9):
        y = head + k * PITCH_PX
        cv2.line(g, (a, y), (b, y), 0, 1)
        cv2.line(g, (c, y), (d, y), 0, 1)
    cv2.rectangle(g, (b, head), (c, foot), 0, 1)
    cv2.rectangle(g, (a - 26, head - landing - 26), (d + 26, head - landing), 0, 4)
    if turn:
        middle = head - landing // 2
        cv2.polylines(g, [np.array([(265, foot - 20), (265, middle), (409, middle), (409, foot - 20)])], False, 0, 1)
    return g


@pytest.mark.parametrize("vertical", [False, True], ids=["bac_ngang", "bac_doc"])
@pytest.mark.parametrize("turn", [True, False], ids=["co_duong_vong", "khong_duong_vong"])
def test_plan_stairs__whole_stair_box_holds_the_landing(turn: bool, vertical: bool) -> None:
    """Hộp thang hai vế tới hết chiếu nghỉ, nên cạnh dài là hướng đi (trước đây chỉ ôm bậc, gần vuông)."""
    g = _two_flights(turn)
    (check,) = plan_stairs(np.ascontiguousarray(g.T) if vertical else g, MM)
    x0, y0, x1, y1 = check.well.box
    if vertical:
        x0, y0, x1, y1 = y0, x0, y1, x1
    assert [y0, y1] == pytest.approx([300 - LANDING_PX, 300 + 8 * PITCH_PX], abs=4)
    assert [x0, x1] == pytest.approx([FLIGHTS_X[0], FLIGHTS_X[3]], abs=3)


@pytest.mark.parametrize("drawn", [4, 5, 7])
@pytest.mark.parametrize("vertical", [False, True], ids=["bac_ngang", "bac_doc"])
def test_plan_stairs__flight_drawn_to_the_cut_line_does_not_shrink_the_box(drawn: int, vertical: bool) -> None:
    """Vế trái 12 bậc, vế phải chỉ vẽ `drawn` bậc phía chân: hộp không co lại còn mỗi khúc đủ hai vế."""
    g = np.full((900, 700), 255, np.uint8)
    a, b, c, d = FLIGHTS_X
    for k in range(12):
        y = 300 + k * PITCH_PX
        cv2.line(g, (a, y), (b, y), 0, 1)
        if k >= 12 - drawn:
            cv2.line(g, (c, y), (d, y), 0, 1)
    cv2.rectangle(g, (b, 300), (c, 300 + 11 * PITCH_PX), 0, 1)
    boxes = [check.well.box for check in plan_stairs(np.ascontiguousarray(g.T) if vertical else g, MM)]
    low, high = (0, 2) if vertical else (1, 3)
    assert min(box[low] for box in boxes) <= 300 + 3
    assert max(box[high] for box in boxes) >= 300 + 10 * PITCH_PX - 3


def test_plan_stairs__floor_tiles_past_the_foot_are_not_treads() -> None:
    """Sàn lát gạch 300 mm trước chân thang, cả trên chiếu nghỉ: nét chạy suốt qua giếng nên không thành bậc."""
    g = _two_flights()
    foot = 300 + 8 * PITCH_PX
    for y in (*range(foot + PITCH_PX, foot + 6 * PITCH_PX, PITCH_PX), *range(300 - LANDING_PX, 300, PITCH_PX)):
        cv2.line(g, (FLIGHTS_X[0] - 20, y), (FLIGHTS_X[3] + 20, y), 0, 1)
    (check,) = plan_stairs(g, MM)
    assert check.well.box[1] == pytest.approx(300 - LANDING_PX, abs=6)
    assert check.well.box[3] <= foot + PITCH_PX + 3


def test_plan_stairs__tiles_of_the_room_behind_the_wall_are_cut_off() -> None:
    """Gạch lát WC ngay sau tường cạnh thang gộp thành vế thứ ba → hộp chỉ còn phần giữa hai tường có thang."""
    g = _two_flights()
    foot, wall = 300 + 8 * PITCH_PX, FLIGHTS_X[3] + 6
    cv2.rectangle(g, (wall, 250), (wall + 13, foot + 40), 0, 4)
    for k in range(9):
        y = 300 + k * PITCH_PX
        cv2.line(g, (wall + 20, y), (wall + 150, y), 0, 1)
    (check,) = plan_stairs(g, MM)
    assert check.well.n_flights == 3
    assert check.well.box[2] <= wall + 4
    assert check.well.box[1] == pytest.approx(300 - LANDING_PX, abs=4)


def test_with_landing__treads_across_both_flights_keep_their_box() -> None:
    """Ô ghi hai vế mà nét chạy suốt, hay không có nét nào: không phân biệt được bậc với gạch lát → giữ nguyên hộp."""
    box = (float(X0), float(Y0), float(X0 + TREAD_PX), float(Y0 + 8 * PITCH_PX))
    well = Stairwell(box, 9, 270.0, 0.0, 0.5, 2, "stair")
    assert plan._with_landing(_stair(9), MM, well) == well
    assert plan._with_landing(np.full((700, 700), 255, np.uint8), MM, well) == well


def _cut_stair(*, beside: bool = True, landing: bool = True) -> NDArray[np.uint8]:
    """Vế đi 5 bậc nét liền rồi 6 bậc nét đứt; `beside`: vế về nét đứt cách 170 mm; `landing`: tường cuối chiếu nghỉ."""
    g = _stair(5)
    _dashed(g, 5, 6)
    left = X0 + TREAD_PX + 20
    if beside:
        for k in range(11):
            y = Y0 + k * PITCH_PX
            for x in range(left, left + TREAD_PX, 14):
                cv2.line(g, (x, y), (min(x + 8, left + TREAD_PX), y), 120, 1)
        cv2.line(g, (left + TREAD_PX + 2, Y0 - 40), (left + TREAD_PX + 2, 690), 0, 8)
    if landing:
        cv2.line(g, (X0 - 4, 650), (690, 650), 0, 6)
    return g


@pytest.mark.parametrize("vertical", [False, True], ids=["bac_ngang", "bac_doc"])
def test_plan_stairs__top_storey_box_holds_the_dashed_rest(vertical: bool) -> None:
    """Tầng trên cùng cũng chỉ vẽ tới nét cắt (can03): hộp ôm cả vế về và chiếu nghỉ; tầng khác giữ vế đi."""
    g = _cut_stair()
    g = np.ascontiguousarray(g.T) if vertical else g
    turn = (1, 0, 3, 2) if vertical else (0, 1, 2, 3)
    (low,) = plan_stairs(g, MM)
    (top,) = plan_stairs(g, MM, top_storey=True)
    assert [low.well.box[k] for k in turn] == pytest.approx([X0, Y0, X0 + TREAD_PX, Y0 + 4 * PITCH_PX], abs=4)
    assert [top.well.box[k] for k in turn] == pytest.approx([X0, Y0, X0 + 2 * TREAD_PX + 20, 647], abs=8)
    assert top.well.n_flights == 2


def test_plan_stairs__top_storey_single_flight_and_whole_stairs() -> None:
    """Không có vế về hay tường chiếu nghỉ thì hộp dừng ở bậc nét đứt cuối; thang vẽ trọn thì không đổi."""
    (alone,) = plan_stairs(_cut_stair(beside=False, landing=False), MM, top_storey=True)
    assert alone.well.n_flights == 1
    assert alone.well.box[3] == pytest.approx(Y0 + 10 * PITCH_PX, abs=3)
    (open_end,) = plan_stairs(_cut_stair(landing=False), MM, top_storey=True)
    assert open_end.well.box[3] == pytest.approx(Y0 + 10 * PITCH_PX, abs=3)
    assert plan_stairs(_stair(9), MM, top_storey=True) == plan_stairs(_stair(9), MM)
    slanted = np.asarray(
        cv2.warpAffine(_stair(9), cv2.getRotationMatrix2D((350, 350), 45, 1), (700, 700), borderValue=255), np.uint8
    )
    assert plan_stairs(slanted, MM, top_storey=True) == plan_stairs(slanted, MM)


@pytest.mark.parametrize("turn", [True, False], ids=["co_duong_vong", "khong_duong_vong"])
def test_plan_stairs__deep_landing_needs_the_turning_line(turn: bool) -> None:
    """Chiếu nghỉ sâu 1,87 m (tum can03) là của thang khi có đường vòng; không có thì có thể là sảnh trước thang."""
    deep = round(1870 / MM)
    (check,) = plan_stairs(_two_flights(turn, deep), MM)
    assert check.well.box[1] == pytest.approx(300 - deep if turn else 300, abs=4)
