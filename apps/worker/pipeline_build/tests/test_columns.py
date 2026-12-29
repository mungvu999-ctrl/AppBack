"""Test cột đứng riêng đọc từ trang (COT-01)."""

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.columns import add_columns
from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.ids import new_spatial_id
from apps.worker.pipeline_build.residual import PageRaster
from packages.domain.spatial import Furniture, Point, Segment, SpatialLayer, Wall
from packages.testing.fixtures.clock import FakeClock

MM = 12.7
LEVEL = "L-0123456789AB"


def _wall(clock: FakeClock, y: int = 2540, height: int = 3600) -> Wall:
    """Tường ngang 5 m ở `y` mm."""
    return Wall(
        id=new_spatial_id("wall", clock),
        level_id=LEVEL,
        centreline=Segment(start=Point(x=1000, y=y), end=Point(x=6000, y=y)),
        thickness_mm=220,
        height_mm=height,
        kind="envelope",
        opening_ids=(),
        confidence=1.0,
        source="ai",
        reviewed=False,
    )


def _columns(gray: NDArray[np.uint8], clock: FakeClock, *, walls: bool = True) -> list[Furniture]:
    """Các cột đọc được trên trang `gray` có một tường."""
    layer = SpatialLayer(walls=(_wall(clock),) if walls else (), openings=(), rooms=(), furniture=())
    page = PageRaster(gray=gray, walls=np.zeros(gray.shape, bool))
    found = add_columns(layer, page, scaling=Scaling(MM, MM), level_id=LEVEL, clock=clock)
    return [item for item in found.furniture if item.kind == "column"]


def _page() -> NDArray[np.uint8]:
    """Trang trắng 12,7 x 10,2 m."""
    return np.full((800, 1000), 255, np.uint8)


def test_add_columns__solid_square_round_and_framed_posts(fake_clock: FakeClock) -> None:
    """Cột vuông tô đặc có đường trục chạy qua, cột tròn trên đế nét mảnh, cột gỗ viền đậm đều thành `column`."""
    page = _page()
    cv2.rectangle(page, (300, 400), (317, 417), 0, -1)
    cv2.line(page, (308, 100), (308, 700), 90, 1)
    cv2.circle(page, (500, 400), 17, 0, -1)
    cv2.rectangle(page, (478, 378), (522, 422), 60, 1)
    cv2.rectangle(page, (700, 400), (717, 417), 0, 3)
    found = sorted(_columns(page, fake_clock), key=lambda item: item.centre.x)
    assert [(item.variant, item.room_id, item.rotation_deg) for item in found] == [
        (None, None, 0.0),
        ("roundColumn", None, 0.0),
        (None, None, 0.0),
    ]
    sides = [item.bounding_box.max.x - item.bounding_box.min.x for item in found]
    assert sides == pytest.approx([229, 445, 254], abs=30)
    assert [item.centre.x for item in found] == pytest.approx([308.5 * MM, 500.5 * MM, 708.5 * MM], abs=20)


def test_add_columns__marks_letters_and_walls_are_not_columns(fake_clock: FakeClock) -> None:
    """Tam giác cốt cao độ, chữ B và D, khối dài, khối dính tường, khối ở khung tên xa nhà đều không phải cột."""
    page = _page()
    cv2.fillPoly(page, [np.array([(300, 400), (318, 400), (309, 416)])], 0)
    cv2.putText(page, "BD", (400, 420), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 3)
    cv2.rectangle(page, (600, 400), (660, 417), 0, -1)
    cv2.rectangle(page, (200, 211), (217, 228), 0, -1)
    assert _columns(page, fake_clock) == []
    far = np.full((1200, 1000), 255, np.uint8)
    cv2.rectangle(far, (300, 1000), (317, 1017), 0, -1)
    assert _columns(far, fake_clock) == []


def test_add_columns__needs_a_page_and_walls(fake_clock: FakeClock) -> None:
    """Không có trang, hay lớp chưa có tường (không biết nhà ở đâu) thì lớp giữ nguyên."""
    page = _page()
    cv2.rectangle(page, (300, 400), (317, 417), 0, -1)
    assert _columns(page, fake_clock, walls=False) == []
    layer = SpatialLayer(walls=(_wall(fake_clock),), openings=(), rooms=(), furniture=())
    assert add_columns(layer, None, scaling=Scaling(MM, MM), level_id=LEVEL, clock=fake_clock) is layer


def test_add_columns__post_in_a_railing_is_kept(fake_clock: FakeClock) -> None:
    """Cột hiên có lan can thấp nối hai bên (can04) vẫn là cột; lớp chỉ có tường thấp thì không biết nhà ở đâu."""
    page = _page()
    cv2.rectangle(page, (300, 391), (337, 428), 0, -1)
    rail = _wall(fake_clock, y=5200, height=1000)
    for walls, count in (((_wall(fake_clock), rail), 1), ((rail,), 0)):
        layer = SpatialLayer(walls=walls, openings=(), rooms=(), furniture=())
        raster = PageRaster(gray=page, walls=np.zeros(page.shape, bool))
        found = add_columns(layer, raster, scaling=Scaling(MM, MM), level_id=LEVEL, clock=fake_clock)
        assert len(found.furniture) == count
