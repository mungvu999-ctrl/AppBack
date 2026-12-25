"""Chuỗi dò cho mặt bằng sản phẩm (`plan_stairs`, `erase_texts`, NHA-56): xoá chữ, ngưỡng bậc, bộ lọc."""

from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.stairs import TextBox, erase_texts, plan_stairs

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
