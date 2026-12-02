"""Chuỗi dò cho mặt bằng sản phẩm (`plan_stairs`, `erase_texts`, NHA-56): xoá chữ, ngưỡng bậc, bộ lọc."""

from typing import Final

import cv2
import numpy as np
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
