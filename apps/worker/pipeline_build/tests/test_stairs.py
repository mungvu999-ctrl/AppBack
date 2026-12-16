"""Thang hình học nối vào `build_layer` (NHA-56, NO-869): cờ `stairs`, tỉ lệ đáng tin, đồ đạc `kind="stair"`."""

from datetime import UTC, datetime
from typing import Final

import cv2
import numpy as np

from apps.worker.pipeline_build.build import BuiltLayer, _stairs
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.tests.helpers import build_wrapped
from packages.ml_contracts.artifacts import BoxPx, PointPx, TextPx, WallPx
from packages.testing.fixtures.clock import FakeClock

_MM_PER_PX: Final = 10.0
_W, _H = 800, 600
_PITCH_PX: Final = 27
"""Bước 270 mm ở 10 mm/px."""
_TREAD_PX: Final = 110
"""Bậc rộng 1,1 m."""


def _page() -> PageRaster:
    """Nhà 7 x 5 m (tường bao 10 px, mặt nạ khớp) có một vế thang 9 bậc giữa nhà."""
    gray = np.full((_H, _W), 255, np.uint8)
    walls = np.zeros((_H, _W), np.uint8)
    cv2.rectangle(walls, (50, 50), (750, 550), 1, 10)
    gray[walls > 0] = 0
    for k in range(9):
        y = 180 + k * _PITCH_PX
        cv2.line(gray, (300, y), (300 + _TREAD_PX, y), 0, 2)
    return PageRaster(gray=gray, walls=walls.astype(np.bool_))


def _wall(x0: float, y0: float, x1: float, y1: float) -> WallPx:
    """Tường px dày 10."""
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=10.0, confidence=0.9)


_WALLS: Final = (_wall(50, 50, 750, 50), _wall(750, 50, 750, 550), _wall(750, 550, 50, 550), _wall(50, 550, 50, 50))
_NOTE: Final = TextPx(text="TL 1/100", box=BoxPx(x_min=5, y_min=5, x_max=100, y_max=20), confidence=0.9)
"""Ghi chú tỉ lệ + 10 px/mm giấy → 10 mm/px đáng tin (như `test_residual`)."""


def _build(*, stairs: bool, furniture: bool = True, trusted: bool = True) -> BuiltLayer:
    """Dựng nhà mẫu; `trusted=False` bỏ ghi chú tỉ lệ (tỉ lệ còn đoán)."""
    return build_wrapped(
        walls=_WALLS,
        texts=(_NOTE,) if trusted else (),
        width_px=_W,
        height_px=_H,
        clock=FakeClock(start=datetime(2026, 1, 1, tzinfo=UTC)),
        page=_page(),
        px_per_paper_mm=10.0 if trusted else None,
        furniture=furniture,
        stairs=stairs,
    )


def _kinds(built: BuiltLayer) -> list[str]:
    """Loại đồ đạc không phải gợi ý mực dư."""
    return [item.kind for item in built.layer.furniture if not item.suggested]


def test_build_layer_stairs_adds_stair_furniture() -> None:
    """Dự án nhiều tầng (`stairs=True`) + tỉ lệ tin → một đồ `stair` nguồn `ai`, giữ qua `to_json`/`from_json`."""
    built = _build(stairs=True)
    assert _kinds(built) == ["stair"]
    (again,) = [f for f in BuiltLayer.from_json(built.to_json()).layer.furniture if not f.suggested]
    assert (again.kind, again.source) == ("stair", "ai")


def test_build_layer_without_stairs_flag_or_trusted_scale_has_no_stair() -> None:
    """Một tầng (`stairs=False`, kể cả tắt đồ đạc) hay tỉ lệ còn đoán → không có thang."""
    assert "stair" not in _kinds(_build(stairs=False))
    assert _kinds(_build(stairs=False, furniture=False)) == []
    assert "stair" not in _kinds(_build(stairs=True, trusted=False))


def test_build_layer_stairs_kept_when_furniture_off() -> None:
    """NO-871: nhà nhiều tầng tắt đồ đạc vẫn có thang (kết cấu), không đồ nào khác, không gợi ý mực dư."""
    built = _build(stairs=True, furniture=False)
    assert [item.kind for item in built.layer.furniture] == ["stair"]


def test_stairs_needs_page_and_scale() -> None:
    """Không trang hay tỉ lệ `None` → `()`; có cả hai → một hộp `stair`, `confidence` trong `[0, 1]`."""
    assert _stairs(None, (), _MM_PER_PX) == ()
    assert _stairs(_page(), (), None) == ()
    (stair,) = _stairs(_page(), (), _MM_PER_PX)
    assert stair.label == "stair"
    assert 0.0 <= stair.confidence <= 1.0
