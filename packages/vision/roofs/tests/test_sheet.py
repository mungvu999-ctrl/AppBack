"""Tờ mái vẽ tay → khối mái (MAI-01, `sheet`, `faces`, `planes`, `blocks`): dạng, vị trí, dốc, cao độ, và các ca không
đọc.

Sai số cho phép: mép 30 mm (hơn 2 px), cốt 40 mm, dốc 0,5°. Bộ nhà thật và bộ sinh ngẫu nhiên đo ở `changes/MAI-01.md`.
"""

import math
import random
from typing import Any

import cv2
import numpy as np
import pytest

from packages.vision.roofs import faces
from packages.vision.roofs.sheet import decode_page, grid_lines, roof_sheet
from packages.vision.roofs.tests.roof_drawing import AXES_X, FULL, MM, WIDTH, RoofDrawing, gable, hip


def read(page: RoofDrawing) -> dict[str, Any]:
    """Đọc cả trang như lúc phân tích bộ bản vẽ."""
    return roof_sheet(decode_page(page.png())[0], FULL, [(*item, 1.0) for item in page.texts])


def blocks(page: RoofDrawing) -> list[dict[str, object]]:
    """Khối đọc được, diện tích lớn trước."""
    found = read(page)
    assert found["status"] == "ok"
    out = found["blocks"]
    assert isinstance(out, list)
    return sorted(out, key=lambda b: -(b["box"][2] - b["box"][0]) * (b["box"][3] - b["box"][1]))


def check(
    page: RoofDrawing,
    block: dict[str, object],
    box: tuple[float, float, float, float],
    sides: dict[tuple[int, int], tuple[float, float]],
) -> None:
    """Khối đúng khung (mm bản vẽ) và các mặt `{hướng: (độ, cốt mép)}`."""
    expected = [*page.page_mm(box[:2]), *page.page_mm(box[2:])]
    assert block["box"] == pytest.approx(expected, abs=30)
    raw = block["sides"]
    assert isinstance(raw, list)
    found = {(dx, dy): (degrees, eave) for dx, dy, degrees, eave in raw}
    assert set(found) == set(sides)
    for down, (degrees, eave) in sides.items():
        assert found[down][0] == pytest.approx(degrees, abs=0.5)
        assert found[down][1] == pytest.approx(eave, abs=40)


UP, DOWN, LEFT, RIGHT = (0, -1), (0, 1), (-1, 0), (1, 0)


def test_gable_has_two_sides_scale_and_axes() -> None:
    """Hai mái: hai mặt đối nhau, tỉ lệ suy từ số ghi giữa trục, trục đúng tới nửa px; khối neo được vào cốt."""
    page = gable()
    found = read(page)
    assert found["mmPerPx"] == pytest.approx(MM, rel=0.002)
    axes = found["axes"]
    assert isinstance(axes, dict)
    assert axes["x"] == pytest.approx([page.page_mm((x, 0))[0] for x in AXES_X], abs=15)
    (block,) = blocks(page)
    assert (block["level"], block["cap"]) == (True, None)
    check(page, block, (500, 500, 14500, 9500), {UP: (30, 3300), DOWN: (30, 3300)})


def test_hip_has_four_sides() -> None:
    """Bốn mái: bốn mặt cùng dốc, cùng mép."""
    page = hip()
    (block,) = blocks(page)
    check(page, block, (500, 500, 14500, 9500), dict.fromkeys((UP, DOWN, LEFT, RIGHT), (25, 3300)))


def test_block_without_level_is_flagged() -> None:
    """Tờ không ghi cốt: hình vẫn đúng, `level` sai để tầng dùng đặt khối ở đỉnh tường."""
    (block,) = blocks(gable(levels=False))
    assert block["level"] is False


def test_slope_comes_from_levels_when_not_written() -> None:
    """Không chữ dốc nào: dốc lấy từ hiệu cốt nóc và cốt mép; mặt không mũi tên lấy chiều nước ra mép ngoài."""
    page = RoofDrawing()
    page.grid()
    page.tiles((500, 500, 14500, 5000), UP)
    page.tiles((500, 5000, 14500, 9500), DOWN)
    page.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    page.line((500, 5000), (14500, 5000))
    page.level("+3.300 mép mái", (11000, 9500))
    page.level("+5.900 đỉnh mái", (11000, 5000))
    degrees = math.degrees(math.atan(2.6 / 4.5))
    (block,) = blocks(page)
    check(page, block, (500, 500, 14500, 9500), {UP: (degrees, 3300), DOWN: (degrees, 3300)})


def _wing() -> RoofDrawing:
    """Mái chính hai dốc 14 x 8 m có mái phụ đâm vuông góc ở phía dưới (hai khe), cùng 30° và cùng cốt mép."""
    page = RoofDrawing()
    page.grid()
    page.line((500, 500), (14500, 500))
    page.line((500, 500), (500, 8500))
    page.line((14500, 500), (14500, 8500))
    page.line((500, 4500), (14500, 4500))
    page.line((500, 8500), (5000, 8500))
    page.line((9000, 8500), (14500, 8500))
    page.line((5000, 8500), (7000, 6500))
    page.line((9000, 8500), (7000, 6500))
    page.line((7000, 6500), (7000, 11000))
    page.line((5000, 8500), (5000, 11000))
    page.line((9000, 8500), (9000, 11000))
    page.line((5000, 11000), (9000, 11000))
    page.arrow((3000, 2000), UP, "i = 30°")
    page.arrow((3000, 7500), DOWN, "i = 30°")
    page.arrow((5500, 10000), LEFT, "i = 30°")
    page.arrow((8500, 10000), RIGHT, "i = 30°")
    page.level("+3.300", (12000, 8500))
    page.level(f"+{3.3 + 4 * math.tan(math.radians(30)):.3f}", (12000, 4500))
    return page


def test_wing_and_main_are_two_blocks() -> None:
    """Mái chính và mái phụ tách thành hai khối, mái phụ kéo tới đầu nóc của nó trong mái chính."""
    page = _wing()
    main, wing = blocks(page)
    check(page, main, (500, 500, 14500, 8500), {UP: (30, 3300), DOWN: (30, 3300)})
    check(page, wing, (5000, 6500, 9000, 11000), {LEFT: (30, 3300), RIGHT: (30, 3300)})


def test_mansard_has_a_flat_cap() -> None:
    """Bốn sườn dốc đứng quanh mặt mái bằng: một khối bốn mặt có `cap` ở cốt mái bằng."""
    page = RoofDrawing()
    page.grid()
    outer = [(500.0, 500.0), (14500.0, 500.0), (14500.0, 9500.0), (500.0, 9500.0)]
    inner = [(1700.0, 1700.0), (13300.0, 1700.0), (13300.0, 8300.0), (1700.0, 8300.0)]
    page.ring(*outer)
    page.ring(*inner)
    for a, b in zip(outer, inner, strict=True):
        page.line(a, b)
    rise = 1.2 * math.tan(math.radians(70))
    page.arrow((7000, 700), UP, "i = 70°")
    page.arrow((7000, 9300), DOWN, "i = 70°")
    page.arrow((700, 5000), LEFT)
    page.arrow((14300, 5000), RIGHT)
    page.level(f"+{7 + rise:.3f} mái bằng", (7000, 5000))
    (block,) = blocks(page)
    check(page, block, (500, 500, 14500, 9500), dict.fromkeys((UP, DOWN, LEFT, RIGHT), (70, 7000)))
    assert block["cap"] == pytest.approx(7000 + rise * 1000, abs=60)


def test_shed_is_one_side() -> None:
    """Mái một dốc: một mặt, mép thấp ở phía mũi tên."""
    page = RoofDrawing()
    page.grid()
    page.tiles((500, 500, 6500, 3500), DOWN)
    page.ring((500, 500), (6500, 500), (6500, 3500), (500, 3500))
    page.arrow((3000, 3000), DOWN, "i = 10°")
    page.level("+2.900", (4500, 3500))
    (block,) = blocks(page)
    check(page, block, (500, 500, 6500, 3500), {DOWN: (10, 2900)})


def test_flat_roof_and_missing_scale_are_not_guessed() -> None:
    """Mái bằng (chỉ có dốc thoát nước) → `noSlopes`; không số giữa trục → `noScale`: không đoán."""
    flat = RoofDrawing()
    flat.grid()
    flat.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    flat.arrow((7000, 5000), DOWN, "i = 2%")
    assert read(flat) == {"status": "noSlopes"}
    bare = gable()
    bare.texts = [item for item in bare.texts if not item[0].isdigit()]
    assert read(bare) == {"status": "noScale"}


def test_noisy_page_is_refused_instead_of_read_for_minutes() -> None:
    """NO-1121: tờ mái đọc được, thêm 400 nét xiên rải khắp trang → `tooDense`, không so từng cặp nét."""
    page, rng = gable(), random.Random(1)  # noqa: S311 - nét nhiễu cho test
    for _ in range(400):
        x, y, angle = rng.uniform(0, 30000), rng.uniform(-4000, 20000), rng.uniform(0, 7)
        page.line((x, y), (x + 1500 * math.cos(angle), y + 1500 * math.sin(angle)))
    refused = read(page)
    assert refused["status"] == "tooDense"
    assert refused["counts"]["slantedEnds"] > faces._MAX_SLANTED_ENDS


@pytest.mark.parametrize(
    ("cap", "counted", "enough"),
    [("_MAX_STROKES", "strokes", 16), ("_MAX_SLANTED_ENDS", "slantedEnds", 16), ("_MAX_CELLS", "cells", 4)],
)
def test_each_work_cap_is_inclusive(monkeypatch: pytest.MonkeyPatch, cap: str, counted: str, enough: int) -> None:
    """Đúng trần vẫn đọc, quá một là dừng và báo số đếm: đếm nét, đầu nét xiên và ô của mái bốn dốc."""
    monkeypatch.setattr(faces, cap, enough)
    assert read(hip())["status"] == "ok"
    monkeypatch.setattr(faces, cap, enough - 1)
    refused = read(hip())
    assert (refused["status"], refused["counts"][counted]) == ("tooDense", enough)


def test_page_is_scaled_to_a3_and_grid_is_page_ratio() -> None:
    """Ảnh trang nhỏ hơn A3 200 dpi được phóng về đúng cỡ; trục trả theo tỉ lệ trang nên không đổi theo cỡ ảnh."""
    page = gable()
    small = cv2.resize(page.image, None, fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA)
    done, data = cv2.imencode(".png", small)
    assert done
    image, size = decode_page(bytes(data))
    assert (size, image.shape[1]) == ((round(WIDTH * 0.75), small.shape[0]), WIDTH)
    expected = [page.px((x, 0))[0] / WIDTH for x in AXES_X]
    assert grid_lines(image, FULL)["x"] == pytest.approx(expected, abs=0.0006)


def test_bad_page_and_degenerate_crop_are_refused() -> None:
    """Không phải ảnh, hay khung hình suy biến → `ValueError` (tầng gọi ghi lỗi của riêng hình đó)."""
    with pytest.raises(ValueError, match="không giải mã được"):
        decode_page(b"not a png")
    blank = np.full((400, 400, 3), 255, dtype=np.uint8)
    with pytest.raises(ValueError, match="suy biến"):
        grid_lines(blank, (0.5, 0.5, 0.001, 0.5))
    assert grid_lines(blank, FULL) == {"x": [], "y": []}
    assert roof_sheet(blank, FULL, []) == {"status": "noScale"}
