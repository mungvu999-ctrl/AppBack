"""Thang cong/xoắn/rẽ quạt (`find_curved_stairs`): ca selfcheck nhân (dương và âm cùng một trang) + biên loại kind."""

from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.stairs import CurvedStair, find_curved_stairs

MM: Final = 8.4667


def _px(mm: float) -> int:
    """mm → px nguyên."""
    return round(mm / MM)


def _spokes(g: NDArray[np.uint8], centre: tuple[int, int], angles_deg: list[float], r_mm: tuple[float, float]) -> None:
    """Vẽ nan quạt từ bán kính trong tới ngoài quanh `centre`."""
    c = np.array(centre)
    for a in angles_deg:
        u = np.array([np.cos(np.radians(a)), np.sin(np.radians(a))])
        cv2.line(g, tuple((c + u * _px(r_mm[0])).astype(int)), tuple((c + u * _px(r_mm[1])).astype(int)), 0, 2)


def _kernel_page() -> NDArray[np.uint8]:
    """Ảnh selfcheck nhân. Dương: thang xoắn 12 nan (r 150-1000 mm), quạt 4 bậc rẽ góc chữ L. Âm: bàn tròn + 6 ghế,
    hoa gió 8 nét qua tâm, cung cửa + cánh, hình tròn gạch chéo. Tường góc rẽ đi qua tâm nên quạt ra 4-6 nét."""
    g = np.full((2400, 2400), 255, np.uint8)
    cv2.circle(g, (500, 500), _px(1000), 0, 2)
    cv2.circle(g, (500, 500), _px(150), 0, 2)
    _spokes(g, (500, 500), [k * 30 + 5 for k in range(12)], (150, 1000))
    o, side = np.array([1300, 300]), _px(1000)
    cv2.rectangle(g, (1300, 300), (1300 + side, 300 + side), 0, 2)
    for a in (11.25, 33.75, 56.25, 78.75):
        r = np.radians(a)
        end = o + side / max(np.cos(r), np.sin(r)) * np.array([np.cos(r), np.sin(r)])
        cv2.line(g, (1300, 300), tuple(end.astype(int)), 0, 2)
    cv2.circle(g, (500, 1500), _px(600), 0, 2)
    for k in range(6):
        a = np.radians(k * 60)
        q = np.array([500, 1500]) + _px(850) * np.array([np.cos(a), np.sin(a)])
        chair = cv2.boxPoints(((q[0], q[1]), (_px(450), _px(450)), k * 60.0)).astype(np.int32)
        cv2.polylines(g, [chair], True, 0, 2)
    t = np.array([1500, 1500])
    for k in range(8):
        u = np.array([np.cos(np.radians(k * 22.5)), np.sin(np.radians(k * 22.5))]) * _px(700)
        cv2.line(g, tuple((t - u).astype(int)), tuple((t + u).astype(int)), 0, 2)
    cv2.circle(g, (1500, 1500), _px(400), 0, 2)
    cv2.ellipse(g, (1900, 2200), (_px(900), _px(900)), 0, 180, 270, 0, 2)
    cv2.line(g, (1900, 2200), (1900, 2200 - _px(900)), 0, 2)
    cv2.circle(g, (1000, 2050), _px(700), 0, 2)
    for k in range(-8, 9):
        y = 2050 + k * _px(80)
        dx = int(np.sqrt(max(0, _px(700) ** 2 - (y - 2050) ** 2)))
        cv2.line(g, (1000 - dx, y), (1000 + dx, y), 0, 1)
    return g


@pytest.fixture(scope="module")
def kernel_fans() -> list[CurvedStair]:
    """Kết quả dò trên ảnh selfcheck, dùng chung."""
    return find_curved_stairs(_kernel_page(), MM)


def test_find_curved_stairs__only_spiral_and_winder_found(kernel_fans: list[CurvedStair]) -> None:
    """Đúng hai quạt (xoắn, rẽ quạt); bàn ghế, hoa gió, cung cửa, tròn gạch chéo bị loại; điểm giảm dần."""
    assert sorted(f.kind for f in kernel_fans) == ["spiral", "winder"]
    assert [f.score for f in kernel_fans] == sorted((f.score for f in kernel_fans), reverse=True)


def test_find_curved_stairs__spiral_geometry(kernel_fans: list[CurvedStair]) -> None:
    """Xoắn: tâm ≈ (500, 500), 12 bậc, bước ≈ 30°, bán kính trong/ngoài ≈ 150/1000 mm."""
    (sp,) = [f for f in kernel_fans if f.kind == "spiral"]
    assert abs(sp.centre[0] - 500) < 10
    assert abs(sp.centre[1] - 500) < 10
    assert sp.n_treads == 12
    assert 27 <= sp.step_deg <= 33
    assert 100 <= sp.r_inner_mm <= 250
    assert 900 <= sp.r_outer_mm <= 1100


def test_find_curved_stairs__winder_centre_at_corner(kernel_fans: list[CurvedStair]) -> None:
    """Rẽ quạt: 4-6 nét (tính cả tường qua góc), tâm ≈ góc trong (1300, 300)."""
    (w,) = [f for f in kernel_fans if f.kind == "winder"]
    assert 4 <= w.n_treads <= 6
    assert abs(w.centre[0] - 1300) < 15
    assert abs(w.centre[1] - 300) < 15


def test_find_curved_stairs__eight_tread_fan_is_curved() -> None:
    """8 nan bước 20° (quét 140°): không đủ 200° cho xoắn, quá 6 bậc cho rẽ quạt → curved."""
    g = np.full((340, 340), 255, np.uint8)
    _spokes(g, (170, 170), [k * 20.0 for k in range(8)], (150, 1000))
    (f,) = find_curved_stairs(g, MM)
    assert f.kind == "curved"
    assert f.n_treads == 8
    assert 18 <= f.step_deg <= 22


def test_find_curved_stairs__many_treads_use_sampled_ransac() -> None:
    """30 nan quanh tâm (> 400 cặp giao điểm): RANSAC lấy mẫu 400 cặp, hạt cố định → vẫn ra một thang xoắn."""
    g = np.full((420, 420), 255, np.uint8)
    _spokes(g, (210, 210), [k * 12.0 for k in range(30)], (400, 1600))
    fans = find_curved_stairs(g, MM)
    assert [f.kind for f in fans] == ["spiral"]
    assert fans[0].n_treads >= 29
    assert find_curved_stairs(g, MM) == fans


def test_find_curved_stairs__blank_page_and_bad_input() -> None:
    """Trang trắng → rỗng; ảnh float → ValueError."""
    assert find_curved_stairs(np.full((80, 80), 255, np.uint8), MM) == []
    with pytest.raises(ValueError, match="uint8"):
        find_curved_stairs(np.zeros((80, 80), np.float64), MM)
