"""`through_windows`: mặt nạ dừng tường ở mép cửa sổ hay chạy liền qua đều cho cùng một bộ tường."""

from collections.abc import Sequence
from typing import Final

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build import window_walls
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.window_walls import through_windows
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, WallPx
from packages.vision.walls.types import VectorizeResult, WallSegment

_PIERS: Final = ((100, 200), (400, 420), (600, 700))
"""Tường ngang dày 30 px, hai cửa sổ 200-400 và 420-600, giữa là trụ 20 px."""
_OLD: Final = (WallPx(start=PointPx(x=100, y=315), end=PointPx(x=200, y=315), thickness_px=30, confidence=0.5),)


def _page(*, through: bool = False, spans: Sequence[tuple[int, int]] = _PIERS) -> PageRaster:
    """Trang 800 x 600; `through`: mô hình tô cả cửa sổ là tường."""
    walls = np.zeros((600, 800), np.bool_)
    for low, high in ((100, 700),) if through else spans:
        walls[300:331, low:high] = True
    return PageRaster(gray=np.where(walls, 0, 255).astype(np.uint8), walls=walls)


def _box(x0: float, y0: float, x1: float, y1: float, label: str = "window") -> DetectionPx:
    return DetectionPx(label=label, confidence=0.9, box=BoxPx(x_min=x0, y_min=y0, x_max=x1, y_max=y1))


WINDOWS: Final = (_box(200, 300, 400, 330), _box(420, 300, 600, 330))


def _turned(page: PageRaster, boxes: Sequence[DetectionPx]) -> tuple[PageRaster, list[DetectionPx]]:
    """Cả trang và hộp chuyển vị: tường ngang thành dọc."""
    flipped = [_box(d.box.y_min, d.box.x_min, d.box.y_max, d.box.x_max, d.label) for d in boxes]
    return PageRaster(gray=page.gray.T.copy(), walls=page.walls.T.copy()), flipped


@pytest.mark.parametrize("vertical", [False, True], ids=["ngang", "doc"])
def test_wall_runs_through_windows_and_piers(vertical: bool) -> None:
    """Hai cửa sổ cách nhau một trụ → một tường suốt, mặt nạ mới phủ cửa sổ, tin không vượt tường gốc."""
    page, boxes = _turned(_page(), WINDOWS) if vertical else (_page(), list(WINDOWS))
    (wall,), filled = through_windows(_OLD, boxes, page)
    along = sorted((wall.start.y, wall.end.y) if vertical else (wall.start.x, wall.end.x))
    assert along == pytest.approx([100, 700], abs=16)
    assert wall.confidence <= 0.5
    assert filled is not None
    assert filled.walls.sum() == 600 * 31
    assert page.walls.sum() < filled.walls.sum()


def test_page_whose_model_already_paints_windows_is_untouched() -> None:
    """Mô hình coi cửa sổ là tường: trả đúng đối tượng vào, không vector hoá lại."""
    page = _page(through=True)
    walls, same = through_windows(_OLD, WINDOWS, page)
    assert walls is _OLD
    assert same is page


def _narrow(kind: str) -> NDArray[np.bool_]:
    """Hộp gần vuông (200-240, 300-330) với tường ở hai đầu, ở góc nhà, hay không đâu cả."""
    walls = np.zeros((600, 800), np.bool_)
    if kind in ("hai-dau", "goc"):
        walls[300:331, 100:200] = True
    if kind == "goc":
        walls[331:500, 200:241] = True
    if kind == "xa":
        walls[100:131, 100:400] = True
    return walls


@pytest.mark.parametrize(("kind", "filled"), [("hai-dau", True), ("goc", False), ("xa", False)])
def test_squarish_window_needs_a_wall_along_one_axis(kind: str, filled: bool) -> None:
    """Cửa sổ hẹp trong tường dày được lấp; hộp vuông ở góc nhà hay trên tường chéo không rõ hướng thì để nguyên."""
    walls = _narrow(kind)
    page = PageRaster(gray=np.full(walls.shape, 255, np.uint8), walls=walls)
    _, after = through_windows(_OLD, [_box(200, 300, 240, 330)], page)
    assert after is not None
    assert bool(after.walls[315, 220]) is filled


@pytest.mark.parametrize("label", ["door", "double_door", "bed"])
def test_only_windows_are_walled(label: str) -> None:
    """Khe cửa đi vẫn để trống như mọi mô hình tường đã học."""
    page = _page()
    assert through_windows(_OLD, [_box(200, 300, 400, 330, label)], page) == (_OLD, page)


def test_nothing_to_redraw_without_page_or_walls() -> None:
    """Không trang, trang lệch khổ mặt nạ, hay không tường nào → nguyên đầu vào."""
    page = _page()
    odd = PageRaster(gray=np.zeros((5, 5), np.uint8), walls=page.walls)
    assert through_windows(_OLD, WINDOWS, None) == (_OLD, None)
    assert through_windows((), WINDOWS, page) == ((), page)
    assert through_windows(_OLD, WINDOWS, odd) == (_OLD, odd)


def test_degenerate_segment_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Một đoạn vector hoá suy biến (hai đầu trùng) không làm hỏng cả tầng."""
    good, bad = WallSegment((0, 0), (90, 0), 9, 0.9), WallSegment((5, 5), (5, 5), 9, 0.9)
    monkeypatch.setattr(window_walls, "vectorize_with_stats", lambda *_: VectorizeResult((good, bad), {}))
    walls, _ = through_windows(_OLD, WINDOWS, _page())
    assert [(wall.end.x, wall.confidence) for wall in walls] == [(90, 0.5)]
