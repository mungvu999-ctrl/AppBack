"""`with_solid_ink`: lấp lỗ trong tường tô đặc, không kéo theo thứ khác màu, nét mảnh hay khối mô hình chưa thấy."""

import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.walls.solid_ink import with_solid_ink


def _page(tone: int = 40) -> tuple[NDArray[np.bool_], NDArray[np.uint8]]:
    """Tường ngang dày 40 px (hàng 100-140, cột 50-750); mô hình thủng cột 300-450."""
    gray = np.full((400, 800), 255, np.uint8)
    gray[100:140, 50:750] = tone
    mask = gray < 200
    mask[100:140, 300:450] = False
    return mask, gray


@pytest.mark.parametrize("tone", [0, 40, 120], ids=["den", "xam-dam", "xam"])
def test_hole_in_a_solid_wall_is_filled(tone: int) -> None:
    """Tường đen hay xám đều lấp trọn, không lấn ra giấy; mặt nạ vào giữ nguyên."""
    mask, gray = _page(tone)
    before = mask.copy()
    assert np.array_equal(with_solid_ink(mask, gray), gray < 200)
    assert np.array_equal(mask, before)


@pytest.mark.parametrize(("tone", "taken"), [(50, True), (70, False)])
def test_only_ink_of_the_wall_tone_joins(tone: int, taken: bool) -> None:
    """Lò sưởi áp sát tường, màu lệch hẳn mực tường: không thành tường dù mô hình chạm một phần."""
    mask, gray = _page()
    gray[200:260, 600:700] = tone
    mask[200:260, 600:635] = True
    assert bool(with_solid_ink(mask, gray)[230, 690]) is taken


@pytest.mark.parametrize(("seen", "taken"), [(20, False), (40, True)])
def test_block_needs_a_share_seen_by_the_model(seen: int, taken: bool) -> None:
    """Khối đặc cùng màu (tủ, chú giải) chỉ thành tường khi mô hình đã nhận ≥ 30 %."""
    mask, gray = _page()
    gray[200:260, 600:700] = 40
    mask[200:260, 600 : 600 + seen] = True
    assert bool(with_solid_ink(mask, gray)[230, 690]) is taken


@pytest.mark.parametrize(("window", "filled"), [(40, True), (80, False)])
def test_mask_that_paints_windows_is_left_alone(window: int, filled: bool) -> None:
    """Mô hình tô cả cửa sổ (giấy trắng) là tường quá một phần mười mặt nạ: không bám mực nên lỗ không chắc là sót."""
    mask, gray = _page()
    gray[100:140, 50 : 50 + window] = 255
    assert bool(with_solid_ink(mask, gray)[120, 375]) is filled


def test_thin_strokes_stay_out() -> None:
    """Nét 8 px cùng màu nối vào tường (kích thước, cánh cửa) mảnh hơn nửa bề dày: không phải thân tường."""
    mask, gray = _page()
    gray[140:300, 200:208] = 40
    assert not with_solid_ink(mask, gray)[150:300].any()


def test_outlined_walls_have_no_ink_to_follow() -> None:
    """Tường vẽ rỗng hai nét hay mặt nạ trống: nguyên mặt nạ."""
    mask, gray = _page()
    blank = np.full_like(gray, 255)
    assert with_solid_ink(mask, blank) is mask
    empty = np.zeros_like(mask)
    assert with_solid_ink(empty, gray) is empty
