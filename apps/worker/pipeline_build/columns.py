"""Cột đứng riêng ở hiên, sảnh xe, giữa nhà (COT-01): khối vuông, chữ nhật hay tròn tô đặc, không dính tường nào.

Mô hình tường chỉ học tường nên bỏ các khối này, 3D thiếu cột đỡ ban công và sân thượng. Trên 43 căn đo, 29 căn có cột
như vậy. Cột dính tường đã nằm trong thân tường nên không tính ở đây.
"""

from collections.abc import Sequence
from typing import Final

import cv2
import numpy as np
import shapely
from numpy.typing import NDArray

from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.ids import new_spatial_id
from apps.worker.pipeline_build.low_walls import FENCE_MM
from apps.worker.pipeline_build.residual import PageRaster
from packages.core.clock import Clock
from packages.domain.spatial import BoundingBox, Furniture, Point, SpatialLayer, Wall, js_round

__all__ = ["add_columns"]

_SOLID_GRAY: Final = 110
"""Cột tô đen đặc; gạch chéo, chữ mảnh và nét màu nhạt hơn."""
_PEN_MM: Final = 90.0
"""Bào mỏng chừng này để nét vẽ, đường trục chạy qua cột rụng đi, chỉ còn khối đặc."""
_SIDE_MM: Final = (150.0, 1100.0)
_SLIM: Final = 2.0
"""Dài tối đa gấp chừng này bề rộng; dài hơn là khúc tường."""
_ROUND: Final = 0.7
_SQUARE: Final = 0.86
"""Phần hộp bao có mực: hình tròn 0,785, hình vuông gần 1; thấp hơn 0,7 là chữ, ký hiệu."""
_MIRROR: Final = 0.85
_FRAME: Final = 0.95
_FRAME_SLIM: Final = 1.15
_RIM_PX: Final = 3
_FRAME_PEN_PX: Final = 2
"""Viền cột vẽ nét bao: khép kín cả bốn cạnh, bút đậm từ 2 px (đồ đạc, đế cột vẽ bút mảnh 1 px)."""
_CLEAR_MM: Final = 150.0
"""Cách mặt tường ít nhất chừng này; gần hơn là trụ liền tường."""
_REACH_MM: Final = 8000.0
"""Cột sảnh xe can03 cách nhà 5,9 m; xa hơn 8 m là chú giải, khung tên."""
_CONFIDENCE: Final = 0.8


def _framed(cell: NDArray[np.bool_]) -> bool:
    """Ô gần vuông có viền đậm khép kín bốn cạnh, ruột trống: cột gỗ, cột thép vẽ nét bao. Chữ B, D hở ở góc phải."""
    rim = _RIM_PX
    sides = (cell[:rim], cell[-rim:], cell[:, :rim].T, cell[:, -rim:].T)
    return max(cell.shape) <= _FRAME_SLIM * min(cell.shape) and all(
        side.any(axis=0).mean() >= _FRAME and side.sum() >= _FRAME_PEN_PX * side.shape[1] for side in sides
    )


def _even(cell: NDArray[np.bool_]) -> bool:
    """Lật trên dưới, lật trái phải vẫn trùng: hình vuông, hình tròn; tam giác cốt cao độ và mũi tên thì lệch hẳn."""
    return all((cell & flip).sum() >= _MIRROR * (cell | flip).sum() for flip in (cell[::-1], cell[:, ::-1]))


def _blocks(gray: NDArray[np.uint8], mm_per_px: float) -> list[tuple[int, int, int, int, bool]]:
    """Khối cỡ cột `(x0, y0, x1, y1, tròn)` tính bằng px: tô đặc (vuông, tròn), hay ô vuông viền đậm."""
    ink, pen = gray < _SOLID_GRAY, max(3, round(_PEN_MM / mm_per_px))
    kernel = np.ones((pen, pen), np.uint8)
    solid = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, kernel)
    found = []
    thick = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((_FRAME_PEN_PX, _FRAME_PEN_PX), np.uint8))
    for mask, framed in ((solid, False), (thick, True)):
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for x, y, w, h, _ in stats[1:].tolist():
            short, long = sorted((w, h))
            if not _SIDE_MM[0] <= short * mm_per_px <= long * mm_per_px <= _SIDE_MM[1] or long > _SLIM * short:
                continue
            cell = mask[y : y + h, x : x + w] > 0
            fill = cell.mean()
            if framed and fill < _ROUND and _framed(cell):
                found.append((x, y, x + w, y + h, False))
            elif not framed and fill >= _ROUND and _even(cell):
                found.append((x, y, x + w, y + h, bool(fill < _SQUARE)))
    return found


def _bodies(walls: Sequence[Wall]) -> shapely.Geometry:
    """Hợp thân các tường cao; lan can, tường rào thấp không che cột đứng ở góc ban công."""
    walls = [wall for wall in walls if wall.height_mm > FENCE_MM]
    lines = shapely.linestrings([[(p.x, p.y) for p in (w.centreline.start, w.centreline.end)] for w in walls])
    return shapely.union_all(shapely.buffer(lines, [w.thickness_mm / 2 for w in walls], cap_style="square"))


def add_columns(
    layer: SpatialLayer, page: PageRaster | None, *, scaling: Scaling, level_id: str, clock: Clock
) -> SpatialLayer:
    """Lớp thêm một món `column` cho mỗi cột đứng riêng gần nhà; không trang hay lớp chưa có tường → giữ nguyên.

    shortcut: chỉ cột tô đặc, thẳng trục; cột vẽ nét bao rỗng hay gạch chéo chưa đọc, thêm khi có hồ sơ vẽ kiểu ấy.
    """
    if page is None or not any(wall.height_mm > FENCE_MM for wall in layer.walls):
        return layer
    house = _bodies(layer.walls)
    columns = []
    for x0, y0, x1, y1, is_round in _blocks(page.gray, scaling.build):
        low, high = scaling.point(x0, y0), scaling.point(x1, y1)
        if not _CLEAR_MM <= shapely.distance(house, shapely.box(low.x, low.y, high.x, high.y)) <= _REACH_MM:
            continue
        columns.append(
            Furniture(
                id=new_spatial_id("furniture", clock),
                level_id=level_id,
                kind="column",
                variant="roundColumn" if is_round else None,
                centre=Point(x=js_round((low.x + high.x) / 2), y=js_round((low.y + high.y) / 2)),
                bounding_box=BoundingBox(min=low, max=high),
                rotation_deg=0.0,
                confidence=_CONFIDENCE,
                source="ai",
                reviewed=False,
            )
        )
    return layer.model_copy(update={"furniture": (*layer.furniture, *columns)}) if columns else layer
