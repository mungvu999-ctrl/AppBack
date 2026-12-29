"""`slanted.slanted_walls`: khe cửa trên tường xiên vẽ tổng hợp 10 mm/px, tường dày 220 mm."""

import math

import cv2
import numpy as np
import pytest

from apps.worker.pipeline_build.slanted import slanted_walls
from packages.ml_contracts.artifacts import BoxPx, DetectionPx

MM = 10.0
SIZE = 400
CENTRE = 200.0
THICK = 22


def _along(angle: float, distance: float) -> tuple[int, int]:
    """Điểm cách tâm trang `distance` px theo hướng `angle` độ."""
    turn = math.radians(angle)
    return round(CENTRE + distance * math.cos(turn)), round(CENTRE + distance * math.sin(turn))


def _page(angle: float, width: float, *, ends: tuple[int, ...] = (-1, 1), thick: int = THICK) -> np.ndarray:
    """Tường nghiêng `angle` độ qua tâm trang, khe rộng `width` px ở giữa; `ends` là những phía có tường."""
    page = np.zeros((SIZE, SIZE), np.uint8)
    turn = math.radians(angle)
    nx, ny = -math.sin(turn) * thick / 2, math.cos(turn) * thick / 2
    for side in ends:
        (x0, y0), (x1, y1) = _along(angle, side * width / 2), _along(angle, side * (width / 2 + 80))
        corners = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
        cv2.fillPoly(page, [np.rint(corners).astype(np.int32)], 1)
    return page > 0


def _box(angle: float, width: float, label: str = "door", thick: int = THICK) -> DetectionPx:
    """Hộp thẳng trục ôm khít khe của `_page`."""
    cos, sin = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    dx, dy = (width * cos + thick * sin) / 2, (width * sin + thick * cos) / 2
    box = BoxPx(x_min=CENTRE - dx, y_min=CENTRE - dy, x_max=CENTRE + dx, y_max=CENTRE + dy)
    return DetectionPx.model_validate({"label": label, "box": box, "confidence": 0.7})


@pytest.mark.parametrize("label", ["door", "window"])
@pytest.mark.parametrize("angle", [30, 45, 60, -30, -45, -60])
def test_slanted_walls__gap_in_a_slanted_wall_gets_a_wall_across_it(angle: int, label: str) -> None:
    """Khe 0,9 m trên tường xiên → một tường đúng hướng, đúng bề dày, dài bằng khe."""
    (wall,) = slanted_walls(_page(angle, 90), [_box(angle, 90, label)], MM)
    dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
    assert abs(math.degrees(math.atan2(dy, dx)) - angle) <= 6
    assert abs(math.hypot(dx, dy) - 90) <= 8
    assert abs(wall.thickness_px - THICK) <= 5


@pytest.mark.parametrize(
    ("solid", "det"),
    [
        pytest.param(_page(45, 90, ends=(1,)), _box(45, 90), id="mot-ma"),
        pytest.param(_page(45, 0), _box(45, 90), id="tam-tren-tuong"),
        pytest.param(_page(45, 90), _box(45, 60), id="hop-khong-khop-khe"),
        pytest.param(_page(45, 30), _box(45, 30), id="khe-hep-hon-cua"),
        pytest.param(_page(45, 90, thick=80), _box(45, 90, thick=80), id="khoi-dac-khong-phai-tuong"),
        pytest.param(_page(0, 90), _box(0, 90), id="tuong-thang-truc"),
        pytest.param(_page(45, 90), _box(45, 90, "bed"), id="khong-phai-o-mo"),
        pytest.param(np.zeros((230, 230), np.bool_), _box(45, 90), id="mep-trang-trang"),
    ],
)
def test_slanted_walls__nothing_added(solid: np.ndarray, det: DetectionPx) -> None:
    """Thiếu má, sai cỡ, tường thẳng trục hay vật khác → không thêm tường nào."""
    assert slanted_walls(solid, [det], MM) == []
