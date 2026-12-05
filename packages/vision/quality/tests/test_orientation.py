"""Ảnh nằm ngang từ dòng chữ (NO-884) trên trang chữ tổng hợp nhỏ (`cv2.putText`), không dữ liệu thật."""

from functools import cache

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.preprocess.tests.drawing import make_drawing
from packages.vision.preprocess.types import RgbImage
from packages.vision.quality.assess import QUALITY_CODES, assess
from packages.vision.quality.orientation import (
    ORIENTATION_LONG_EDGE_PX,
    estimate_orientation,
    orientation_gray,
)

_WORDS = ("Phong ngu", "bep khach", "hanh lang", "kho do", "tang hai", "lop gach", "thep dk")
_NUMBERS = ("12500", "36000", "45000", "30500", "21000", "60000", "15500")
_PAGE_W, _PAGE_H = 2400, 1600


@cache
def _page(words: tuple[str, ...]) -> NDArray[np.uint8]:
    """Trang xám 2.400 x 1.600: lưới nhãn chữ ngang (mỗi nhãn ≥ 5 ký tự) phủ cả trang, như nhãn phòng bản vẽ."""
    page = np.full((_PAGE_H, _PAGE_W), 255, np.uint8)
    for row, y in enumerate(range(60, _PAGE_H - 40, 70)):
        for col, x in enumerate(range(40, _PAGE_W - 300, 260)):
            word = words[(row * 7 + col) % len(words)]
            cv2.putText(page, word, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 0, 1, cv2.LINE_AA)
    return page


def _rotated(page: NDArray[np.uint8], angle: int) -> NDArray[np.uint8]:
    """`page` xoay `angle` độ theo chiều kim đồng hồ (bội của 90)."""
    return np.ascontiguousarray(np.rot90(page, -(angle // 90)))


@pytest.mark.parametrize(
    ("angle", "quarter_turn", "expected"), [(0, False, None), (90, True, 90), (180, False, None), (270, True, 270)]
)
def test_estimate_orientation_reads_text_direction(angle: int, *, quarter_turn: bool, expected: int | None) -> None:
    """Chữ thường ngang (chữ cao `h k l b d` làm đỉnh gồ ghề) xoay 90/270° theo chiều kim đồng hồ → nằm ngang, đúng
    góc; 0° và 180° → chữ chạy ngang, không báo góc (180° không tách được khỏi 0°)."""
    estimate = estimate_orientation(_rotated(_page(_WORDS), angle))
    assert estimate.quarter_turn is quarter_turn
    assert estimate.angle_deg == expected
    assert max(estimate.long_chars) > 0


def test_estimate_orientation_sideways_digits_have_no_direction() -> None:
    """Dòng chữ số dọc (đỉnh và chân đều phẳng, không dấu): biết ảnh nằm ngang nhưng không biết chiều → `None`."""
    estimate = estimate_orientation(_rotated(_page(_NUMBERS), 90))
    assert estimate.quarter_turn is True
    assert estimate.angle_deg is None


def test_estimate_orientation_without_text_is_unknown() -> None:
    """Bản vẽ chỉ có nét (không chữ) → không kết luận, không bằng chứng."""
    gray = cv2.cvtColor(make_drawing(1200, 900), cv2.COLOR_RGB2GRAY)
    estimate = estimate_orientation(np.asarray(gray, dtype=np.uint8))
    assert (estimate.quarter_turn, estimate.angle_deg, estimate.long_chars) == (None, None, (0.0, 0.0))


def test_estimate_orientation_mixed_directions_is_unknown() -> None:
    """Nửa trái chữ ngang, nửa phải cùng khối chữ đó xoay dọc: không hướng nào gấp 4 lần hướng kia → không kết luận."""
    square = _page(_WORDS)[:_PAGE_H, :_PAGE_H]
    estimate = estimate_orientation(np.ascontiguousarray(np.hstack([square, _rotated(square, 90)])))
    assert estimate.quarter_turn is None
    assert estimate.angle_deg is None
    assert min(estimate.long_chars) > 0


@pytest.mark.parametrize(
    ("words", "angle", "metrics"),
    [
        (_WORDS, 0, None),
        (_WORDS, 90, {"orientationDeg": 90.0}),
        (_WORDS, 180, None),
        (_WORDS, 270, {"orientationDeg": 270.0}),
        (_NUMBERS, 90, {}),
    ],
    ids=["upright", "cw90", "upside_down", "cw270", "sideways_unknown_direction"],
)
def test_assess_warns_sideways_image(words: tuple[str, ...], angle: int, metrics: dict[str, float] | None) -> None:
    """`assess`: ảnh nằm ngang có đúng một `ORIENTATION_ROTATED`, mức `attention`, cả ảnh, `orientationDeg` khi rõ
    chiều (QA-03: ảnh xoay 90° từng chỉ báo nghiêng 0,0°); ảnh đứng hay lộn ngược không có."""
    gray = _rotated(_page(words), angle)
    report = assess(RgbImage(np.ascontiguousarray(np.stack([gray] * 3, axis=-1))))
    found = [f for f in report.findings if f.code == QUALITY_CODES[7]]
    if metrics is None:
        assert not found
        return
    assert len(found) == 1
    assert found[0].severity == "attention"
    assert dict(found[0].metrics) == metrics
    assert report.level != "good"


def test_orientation_gray_caps_long_edge() -> None:
    """Ảnh lớn hơn trần thu về cạnh dài `ORIENTATION_LONG_EDGE_PX` giữ tỉ lệ; ảnh nhỏ giữ nguyên kích thước."""
    big = RgbImage(np.full((20, ORIENTATION_LONG_EDGE_PX * 2, 3), 255, np.uint8))
    assert orientation_gray(big).shape == (10, ORIENTATION_LONG_EDGE_PX)
    small = RgbImage(np.full((20, 30, 3), 255, np.uint8))
    assert orientation_gray(small).shape == (20, 30)
