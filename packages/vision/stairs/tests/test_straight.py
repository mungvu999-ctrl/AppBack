"""Thang thẳng (`find_stairs`): ca selfcheck của nhân và các ca biên trong `stairs_geom_report.md`."""

from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.stairs import Stairwell, find_stairs

MM: Final = 8.4667
"""mm/px của bản render 300 dpi ở tỉ lệ 1:100, như mọi ảnh đo của nhân."""
PITCH_PX: Final = int(270 / MM)
TREAD_PX: Final = int(1100 / MM)


def _page(h: int = 700, w: int = 700) -> NDArray[np.uint8]:
    """Trang trắng."""
    return np.full((h, w), 255, np.uint8)


def _treads(g: NDArray[np.uint8], x0: int, y0: int, gaps_px: list[int], width_px: int) -> None:
    """Vẽ nét bậc ngang dày 2 px bắt đầu ở (x0, y0), khe giữa hai nét kề lấy lần lượt từ `gaps_px`."""
    y = y0
    for gap in [0, *gaps_px]:
        y += gap
        cv2.line(g, (x0, y), (x0 + width_px, y), 0, 2)


@pytest.fixture(scope="module")
def kernel_page() -> NDArray[np.uint8]:
    """Ảnh selfcheck của nhân: thang hai vế 2 x 9 bậc, lưới gạch 300 mm rộng 2,7 m, gạch vật liệu bước 50 mm."""
    g = _page(1500, 1500)
    for k in range(9):
        y = 200 + k * PITCH_PX
        cv2.line(g, (200, y), (200 + TREAD_PX, y), 0, 2)
        cv2.line(g, (200 + TREAD_PX + 20, y), (200 + 2 * TREAD_PX + 20, y), 0, 2)
    q = int(300 / MM)
    for k in range(10):
        cv2.line(g, (800, 800 + k * q), (800 + 9 * q, 800 + k * q), 0, 1)
        cv2.line(g, (800 + k * q, 800), (800 + k * q, 800 + 9 * q), 0, 1)
    for k in range(40):
        cv2.line(g, (100, 900 + k * 6), (100 + TREAD_PX, 900 + k * 6), 0, 1)
    return g


@pytest.fixture(scope="module")
def kernel_wells(kernel_page: NDArray[np.uint8]) -> list[Stairwell]:
    """Kết quả dò trên ảnh selfcheck, dùng chung cho các phép kiểm."""
    return find_stairs(kernel_page, MM)


def test_find_stairs__two_flights_merge_into_one_stairwell(kernel_wells: list[Stairwell]) -> None:
    """Hai vế cách 20 px gộp thành một ô 18 bậc; lưới gạch và gạch vật liệu không ra ô nào (ca selfcheck nhân)."""
    assert len(kernel_wells) == 1
    w = kernel_wells[0]
    assert w.kind == "stair"
    assert w.n_treads == 18
    assert w.n_flights == 2
    assert 250 <= w.pitch_mm <= 290
    assert w.angle_deg == 0.0
    assert w.box[0] < 210
    assert w.box[2] > 200 + 2 * TREAD_PX
    assert 0.9 <= w.score <= 0.95
    assert w.merged == 1


def test_find_stairs__tile_rows_beside_the_flights_stay_out_of_the_well() -> None:
    """Ba nét gạch 300 mm của phòng vệ sinh sát thang (không có nét dọc nên luật lưới gạch không bắt) không gộp vào ô
    thang bước 270 mm: ô chỉ gồm hai vế, cạnh dài vẫn dọc đường đi. Hai vế cùng bước thì vẫn gộp."""
    g = _page(900, 900)
    for k in range(9):
        y = 200 + k * PITCH_PX
        cv2.line(g, (200, y), (200 + TREAD_PX, y), 0, 2)
        cv2.line(g, (200 + TREAD_PX + 20, y), (200 + 2 * TREAD_PX + 20, y), 0, 2)
    tile_x = 200 + 2 * TREAD_PX + 40
    _treads(g, tile_x, 230, [int(300 / MM)] * 2, int(1650 / MM))
    wells = sorted(find_stairs(g, MM), key=lambda w: -w.n_treads)
    assert [(w.n_treads, w.n_flights, w.kind) for w in wells] == [(18, 2, "stair"), (3, 1, "steps")]
    assert wells[0].box[2] < tile_x


def test_find_stairs__bgr_input_matches_gray(kernel_page: NDArray[np.uint8], kernel_wells: list[Stairwell]) -> None:
    """Ảnh BGR cho đúng kết quả của ảnh xám."""
    bgr = np.asarray(cv2.cvtColor(kernel_page, cv2.COLOR_GRAY2BGR), dtype=np.uint8)
    assert find_stairs(bgr, MM) == kernel_wells


def test_find_stairs__four_treads_are_steps() -> None:
    """4 nét đều bước → "steps" (bậc ngoài nhà; tầng sau không dùng)."""
    g = _page()
    _treads(g, 100, 100, [PITCH_PX] * 3, TREAD_PX)
    (w,) = find_stairs(g, MM)
    assert w.kind == "steps"
    assert w.n_treads == 4
    assert w.n_flights == 1


def test_find_stairs__vertical_stair_counted_once_like_horizontal() -> None:
    """NO-868: lưới 4° của nhân để 90° nằm đúng biên ô 88°/92° nên 9 bậc dọc ra 18 bậc, hai vế. Lưới 4,5° có 90° là
    tâm ô: thang dọc cho đúng số bậc, một vế, như chính nó xoay ngang."""
    vertical, horizontal = _page(), _page()
    for k in range(9):
        cv2.line(vertical, (100 + k * PITCH_PX, 100), (100 + k * PITCH_PX, 100 + TREAD_PX), 0, 2)
    _treads(horizontal, 100, 100, [PITCH_PX] * 8, TREAD_PX)
    (v,) = find_stairs(vertical, MM)
    (h,) = find_stairs(horizontal, MM)
    assert (v.n_treads, v.n_flights, v.angle_deg) == (9, 1, 90.0)
    assert (h.n_treads, h.n_flights, h.angle_deg) == (9, 1, 0.0)
    assert v.pitch_mm == h.pitch_mm


def test_find_stairs__irregular_pitch_is_not_a_flight() -> None:
    """Khe xen 210/340 mm: đủ để liên kết nhưng < 70 % khe trong ±20 % trung vị → không phải vế."""
    g = _page()
    _treads(g, 100, 60, [round(210 / MM), round(340 / MM)] * 4, TREAD_PX)
    assert find_stairs(g, MM) == []


def test_find_stairs__pitch_below_range_is_not_a_flight() -> None:
    """Bước đều ~212 mm: liên kết được (≥ 200) nhưng trung vị < 220 mm → không nhận."""
    g = _page()
    _treads(g, 100, 100, [25] * 8, TREAD_PX)
    assert find_stairs(g, MM) == []


def test_find_stairs__well_longer_than_nine_metres_is_dropped() -> None:
    """40 bậc 250 mm = đường đi ~10 m > 9 m: hoa văn sàn/mái, không phải ô thang."""
    g = _page(1400, 400)
    _treads(g, 100, 50, [round(250 / MM)] * 39, round(2000 / MM))
    assert find_stairs(g, MM) == []


def test_find_stairs__tile_grid_alone_is_dropped() -> None:
    """Lưới gạch vuông 300 mm: hai vế vuông góc chồng nhau → bỏ cả hai."""
    g = _page()
    q = round(300 / MM)
    for k in range(8):
        cv2.line(g, (100, 100 + k * q), (100 + 7 * q, 100 + k * q), 0, 1)
        cv2.line(g, (100 + k * q, 100), (100 + k * q, 100 + 7 * q), 0, 1)
    assert find_stairs(g, MM) == []


def test_find_stairs__blank_page_and_bad_scale() -> None:
    """Trang trắng → rỗng; thước 0 → ValueError trước khi dò."""
    assert find_stairs(_page(), MM) == []
    with pytest.raises(ValueError, match="mm_per_px"):
        find_stairs(_page(), 0.0)
