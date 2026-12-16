"""Bộ lọc thang (`filter_stairs`) và nối vế (`merge_flights`): ca selfcheck nhân + từng phép thử của report s4."""

from dataclasses import replace
from typing import Final

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.stairs import StairCheck, Stairwell, TextBox, filter_stairs, merge_flights

MM: Final = 8.4667
P: Final = 270 / MM
"""Bước bậc 270 mm theo px."""
W: Final = 1100 / MM
"""Bề rộng vế 1,1 m theo px."""
STAIR: Final = Stairwell(
    box=(200, 150, 200 + W, 150 + 8 * P), n_treads=9, pitch_mm=270, angle_deg=0.0, score=0.7, n_flights=1, kind="stair"
)


def _kernel_page() -> NDArray[np.uint8]:
    """Ảnh selfcheck nhân: thang 9 bậc + chiếu nghỉ + mũi tên + tường trái, lưới gạch 12 x 12, gạch chéo 45° trong
    phòng, vế thẳng tách đôi 6 + 6 (khe chiếu nghỉ 900 mm)."""
    g = np.full((2000, 2400), 255, np.uint8)
    p, w = int(P), int(W)
    for k in range(9):
        cv2.line(g, (200, 150 + k * p), (200 + w, 150 + k * p), 0, 2)
    cv2.rectangle(g, (190, 150), (196, 150 + 8 * p + int(1200 / MM)), 0, -1)
    cv2.line(g, (200 + w // 2, 155), (200 + w // 2, 150 + 8 * p - 5), 0, 1)
    q = int(300 / MM)
    for k in range(13):
        cv2.line(g, (900, 150 + k * q), (900 + 12 * q, 150 + k * q), 0, 1)
        cv2.line(g, (900 + k * q, 150), (900 + k * q, 150 + 12 * q), 0, 1)
    for k in range(12):
        o = int(k * 250 / MM * 1.414)
        cv2.line(g, (300 + o, 1500), (300 + o + 110, 1390), 0, 1)
    cv2.rectangle(g, (250, 1340), (950, 1560), 0, 3)
    for k in range(6):
        x = 1500 + k * p
        cv2.line(g, (x, 1400), (x, 1400 + w), 0, 2)
        cv2.line(g, (x + 5 * p + int(900 / MM), 1400), (x + 5 * p + int(900 / MM), 1400 + w), 0, 2)
    return g


@pytest.fixture(scope="module")
def page() -> NDArray[np.uint8]:
    """Ảnh selfcheck dùng chung cả module."""
    return _kernel_page()


@pytest.fixture(scope="module")
def kernel_checks(page: NDArray[np.uint8]) -> list[StairCheck]:
    """Phán quyết cho bốn ô của selfcheck: thang, lưới gạch, gạch chéo, thang bước 100 mm (có chữ số bậc, mặt nạ)."""
    q = 300 / MM
    tile = Stairwell((900, 150 + 3 * q, 900 + 12 * q, 150 + 8 * q), 6, 300, 0.0, 0.7, 1, "stair")
    hatch = Stairwell((300, 1390, 300 + 12 * 250 / MM * 1.414 + 110, 1500), 12, 250, 135.0, 0.7, 1, "stair")
    fine = replace(STAIR, pitch_mm=100)
    walls = np.zeros_like(page)
    walls[150 : 150 + int(8 * P), 186:198] = 255
    texts = [TextBox(str(k + 1), (240, 150 + k * P + 5, 255, 150 + k * P + 25)) for k in range(8)]
    return filter_stairs(page, MM, [STAIR, tile, hatch, fine], texts=texts, walls=walls)


def test_filter_stairs__real_stair_kept_with_evidence(kernel_checks: list[StairCheck]) -> None:
    """Thang thật: giữ, đủ bốn bằng chứng (chiếu nghỉ, số bậc, tường, mũi tên), điểm > 0,6."""
    r = kernel_checks[0]
    assert r.keep
    assert r.reason == "ok"
    assert {"landing", "step numbers", "wall along side", "arrow along run"} <= set(r.evidence)
    assert r.stair_score > 0.6
    assert r.well is STAIR


def test_filter_stairs__tile_grid_dropped(kernel_checks: list[StairCheck]) -> None:
    """Lưới gạch: loại vì grid/continues, điểm < 0,3."""
    r = kernel_checks[1]
    assert not r.keep
    assert r.reason.startswith(("grid", "continues"))
    assert r.stair_score < 0.3


def test_filter_stairs__oblique_hatch_dropped(kernel_checks: list[StairCheck]) -> None:
    """Gạch chéo 45° trong phòng vuông: chéo mọi tường → hatch."""
    r = kernel_checks[2]
    assert not r.keep
    assert r.reason.startswith("hatch: oblique to walls")


def test_filter_stairs__fine_pitch_is_hatch(kernel_checks: list[StairCheck]) -> None:
    """Bước 100 mm < 150 mm → "hatch: pitch 100 mm", điểm kẹp 0,25 dù đủ bằng chứng."""
    r = kernel_checks[3]
    assert not r.keep
    assert r.reason == "hatch: pitch 100 mm"
    assert r.stair_score == 0.25


def test_filter_stairs__words_in_rows_is_table(page: NDArray[np.uint8]) -> None:
    """Chữ (không phải số) ở mọi hàng giữa các nét → bảng."""
    texts = [TextBox("Phong ngu", (205, 150 + k * P + 5, 320, 150 + k * P + 25)) for k in range(8)]
    (r,) = filter_stairs(page, MM, [STAIR], texts=texts)
    assert not r.keep
    assert r.reason.startswith("table: words in")


def test_filter_stairs__few_words_or_rows_is_not_table(page: NDArray[np.uint8]) -> None:
    """< 3 chữ, hoặc 3 chữ cùng một hàng (< 40 % hàng): không phải bảng; số bậc không liên tiếp không là bằng chứng."""
    two = [TextBox("Phong", (205, 160, 260, 180)), TextBox("Bep", (205, 200, 260, 220))]
    one_row = [TextBox(f"Phong {k}", (205 + 40 * k, 160, 240 + 40 * k, 180)) for k in range(3)]
    jumbled = [TextBox(str(v), (240, 150 + k * P + 5, 255, 150 + k * P + 25)) for k, v in enumerate((1, 5, 9, 3))]
    few_numbers = jumbled[:2]
    for texts in (two, one_row, jumbled, few_numbers):
        (r,) = filter_stairs(page, MM, [STAIR], texts=texts)
        assert r.keep, texts
        assert "step numbers" not in r.evidence


def test_filter_stairs__too_many_lines_is_hatch(page: NDArray[np.uint8]) -> None:
    """> 40 nét → hatch, dù bước nằm trong dải bậc."""
    (r,) = filter_stairs(page, MM, [replace(STAIR, n_treads=41)])
    assert r.reason.startswith("hatch: 41 lines")


def test_filter_stairs__two_flights_is_evidence(page: NDArray[np.uint8]) -> None:
    """n_flights ≥ 2 → bằng chứng "two flights"; không mặt nạ, không chữ → không có tường, số bậc."""
    (r,) = filter_stairs(page, MM, [replace(STAIR, n_flights=2)])
    assert r.keep
    assert "two flights" in r.evidence
    assert "wall along side" not in r.evidence
    assert "step numbers" not in r.evidence


def test_filter_stairs__empty_wall_mask_gives_no_wall(page: NDArray[np.uint8]) -> None:
    """Mặt nạ toàn 0: không có bằng chứng tường."""
    (r,) = filter_stairs(page, MM, [STAIR], walls=np.zeros_like(page))
    assert "wall along side" not in r.evidence


def test_filter_stairs__wall_mask_size_mismatch_raises(page: NDArray[np.uint8]) -> None:
    """Mặt nạ khác kích thước ảnh → ValueError (không đoán resize)."""
    with pytest.raises(ValueError, match="mặt nạ tường"):
        filter_stairs(page, MM, [STAIR], walls=np.zeros((10, 10), np.uint8))


def _stair_page(h: int, w: int, n: int, width_px: int, y0: int = 60) -> NDArray[np.uint8]:
    """Trang chỉ có `n` nét bậc ngang bước 270 mm, rộng `width_px`, bắt đầu ở x = 60, y = `y0`."""
    g = np.full((h, w), 255, np.uint8)
    for k in range(n):
        cv2.line(g, (60, y0 + k * int(P)), (60 + width_px, y0 + k * int(P)), 0, 2)
    return g


def _well(x0: float, y0: float, n: int, width_px: float) -> Stairwell:
    """Ô thang ngang `n` bậc bước 270 mm có góc trên trái (x0, y0)."""
    return Stairwell((x0, y0, x0 + width_px, y0 + (n - 1) * int(P)), n, 270, 0.0, 0.7, 1, "stair")


def test_filter_stairs__wide_single_flight_dropped() -> None:
    """Bậc 2 m, một vế → wide."""
    width = round(2000 / MM)
    g = _stair_page(600, 500, 9, width)
    (r,) = filter_stairs(g, MM, [_well(60, 60, 9, width)])
    assert not r.keep
    assert "wide: tread" in r.reason


def test_filter_stairs__pattern_continuing_both_ends_dropped() -> None:
    """22 nét đều bước, ô ôm 8 nét giữa → vùng cắt thấy ≥ 3 nét đều bước ngoài mỗi đầu: continues."""
    g = _stair_page(800, 400, 22, int(W))
    (r,) = filter_stairs(g, MM, [_well(60, 60 + 7 * int(P), 8, int(W))])
    assert not r.keep
    assert "continues:" in r.reason


def test_filter_stairs__diagonal_inside_box_is_break_line() -> None:
    """Nét chéo trong hộp, không nét dọc giữa vế → bằng chứng "break line"; vế chạm mép ảnh → không chiếu nghỉ."""
    n = 9
    g = _stair_page(60 + (n - 1) * int(P) + 20, 400, n, int(W))
    cv2.rectangle(g, (60, 20), (60 + int(W), 28), 0, -1)  # tường ngay trên đầu vế: phía trên không trống
    cv2.line(g, (62, 150), (187, 86), 0, 1)  # 27° so với bậc: mỗi đoạn giữa hai bậc ~68 px > 0,4 bề rộng vế
    (r,) = filter_stairs(g, MM, [_well(60, 60, n, int(W))])
    assert "break line" in r.evidence
    assert "arrow along run" not in r.evidence
    assert "landing" not in r.evidence


def test_filter_stairs__tiny_box_has_no_lines() -> None:
    """Hộp vài px: vùng cắt < 8 px nên không có nét nào — không phủ định, không bằng chứng nét."""
    g = np.full((100, 100), 255, np.uint8)
    tiny = Stairwell((50, 50, 52, 52), 5, 270, 0.0, 0.5, 1, "stair")
    (r,) = filter_stairs(g, MM, [tiny])
    assert r.keep
    assert set(r.evidence) <= {"landing"}


def test_merge_flights__split_flight_joins_side_by_side_does_not(page: NDArray[np.uint8]) -> None:
    """Vế 6 + 6 nối đuôi qua chiếu nghỉ 900 mm → một ô 12 bậc; vế đặt cạnh nhau (cùng hướng) không nối."""
    x0, gap = 1500, 5 * P + 900 / MM
    a = Stairwell((x0, 1400, x0 + 5 * P, 1400 + W), 6, 270, 90.0, 0.6, 1, "stair")
    b = replace(a, box=(x0 + gap, 1400, x0 + gap + 5 * P, 1400 + W), score=0.8)
    side = replace(a, box=(x0, 1400 + W + 20, x0 + 5 * P, 1400 + 2 * W + 20))
    merged = merge_flights([a, b, side], MM)
    assert len(merged) == 2
    (joined,) = [d for d in merged if d.n_treads == 12]
    assert joined.merged == 2
    assert joined.score == 0.8
    assert joined.kind == "stair"
    assert joined.box == (x0, 1400, x0 + gap + 5 * P, 1400 + W)


def test_merge_flights__far_or_turned_flights_stay_apart() -> None:
    """Khe ≥ 1,2 m hoặc lệch hướng > 5° → không nối; hai ô 2 bậc nối lại vẫn là "steps"."""
    x0, gap = 1500, 5 * P + 900 / MM
    a = Stairwell((x0, 1400, x0 + 5 * P, 1400 + W), 6, 270, 90.0, 0.6, 1, "stair")
    far = replace(a, box=(x0 + gap + 400 / MM, 1400, x0 + gap + 400 / MM + 5 * P, 1400 + W))
    assert len(merge_flights([a, far], MM)) == 2
    turned = replace(a, box=(x0 + gap, 1400, x0 + gap + 5 * P, 1400 + W), angle_deg=0.0)
    assert len(merge_flights([a, turned], MM)) == 2
    small = replace(a, n_treads=2, kind="steps")
    near = replace(small, box=(x0 + 5 * P + 20, 1400, x0 + 10 * P + 20, 1400 + W))
    (joined,) = merge_flights([small, near], MM)
    assert joined.n_treads == 4
    assert joined.kind == "steps"
