"""Đọc bù bồn cây xây ở ban công, mép sân thượng mà mô hình tường bỏ sót (KHUNG-01, NO-1130).

Bồn vẽ như một bức tường rất dày: dải 300-1100 mm gạch chéo thưa, hai mặt dài là nét bao đậm hoặc mặt tường nhà. Mô hình
tường chưa thấy tường nào dày như thế nên bỏ qua. Tìm từ gạch chéo ra dải, rồi mới đòi nét bao hai bên: mảng gạch chéo
không viền là ký hiệu mái, ô trống. Chỉ xét hướng ngang/dọc.

Thêm vào lớp sau cùng, khi phòng và ô mở đã xong: bồn đứng ngay trước cửa sổ, thêm sớm hơn thì cửa sổ gắn nhầm sang nó.
"""

from collections.abc import Sequence
from typing import Final

import cv2
import numpy as np
import shapely
from numpy.typing import NDArray

from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.ids import new_spatial_id
from apps.worker.pipeline_build.jambs import pen_ink
from apps.worker.pipeline_build.low_walls import FENCE_MM, RAILING_MM
from apps.worker.pipeline_build.residual import PageRaster
from packages.core.clock import Clock
from packages.domain.rules_ai import outline_contains
from packages.domain.rules_ai.constants import EXTERIOR_PROBE_MM
from packages.domain.spatial import Segment, SpatialLayer, Wall
from packages.domain.spatial.thickness import STANDARD_THICKNESSES_MM

__all__ = ["add_planters"]

Mask = NDArray[np.bool_]

_FAINT_GRAY: Final = 200
"""Gạch chéo vẽ bút mảnh, xám."""
_HATCH_MM: Final = 170.0
"""Nét chéo dài từ chừng này mỗi chiều; ngắn hơn là nét chữ, đồ đạc."""
_SPACING_MM: Final = 280.0
"""Hai nét gạch chéo của bồn cách nhau tới chừng này."""
_WIDTH_MM: Final = (280.0, 1100.0)
"""Bề rộng bồn; hẹp hơn là tường, rộng hơn là ô sàn, mái."""
_LENGTH_MM: Final = 1100.0
_CORE_MM: Final = 750.0
"""Khúc gạch chéo đủ bề rộng: hai đầu dải bị cắt chéo 45° nên ngắn hơn bồn tới một bề rộng."""
_SLIM: Final = 1.8
"""Dài ít nhất gấp chừng này bề rộng: mảng gần vuông là cột, hộp kỹ thuật."""
_EDGE_MM: Final = 60.0
"""Nét bao nằm trong tầm này quanh mép dải."""
_EDGE_MIN: Final = 0.8
_DRAWN_MIN: Final = 0.4
"""Kể cả ở góc bồn chữ L, mỗi mép dài phải có nét bao trên chừng này chiều dài."""
_SLIVER: Final = 0.7
"""Tường thấp mỏng hơn 70 % bề rộng dải và nằm trong dải là mô hình chỉ thấy một mép bồn."""
_SLIVER_MM: Final = 200
_SOLID_MAX: Final = 0.6
"""Gạch chéo là nét thưa; đặc mực hơn là mảng tô: cột, dải màu của tờ quảng cáo, chữ cỡ lớn."""
_KNOWN_PAD_PX: Final = 3
"""Tim tường đo lệch vài px: nới thân để viền tường không còn sót thành dải."""
_CONFIDENCE: Final = 0.5


def _hatched(faint: Mask, mm_per_px: float) -> NDArray[np.uint8]:
    """Vùng gạch chéo: các nét xiên 45° đủ dài, khép khe giữa chúng."""
    size = max(5, round(_HATCH_MM / mm_per_px))
    ink, gap = faint.astype(np.uint8), max(3, round(_SPACING_MM / mm_per_px))
    slash = np.eye(size, dtype=np.uint8)
    strokes = [cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel) for kernel in (slash, slash[::-1])]
    lines = np.maximum(*strokes)
    return np.asarray(cv2.morphologyEx(lines, cv2.MORPH_CLOSE, np.ones((gap, gap), np.uint8)), np.uint8)


def _edged(rows: Mask, beyond: NDArray[np.uint8]) -> bool:
    """Nét chạy gần suốt dải hàng `rows`; chỗ gạch chéo chạy tiếp ra `beyond` là góc bồn chữ L nên được trống."""
    drawn = rows.any(axis=0)
    return bool(drawn.mean() >= _DRAWN_MIN and (drawn | beyond.any(axis=0)).mean() >= _EDGE_MIN)


def _full_length(rims: Sequence[Mask], left: int, right: int, most: int) -> tuple[int, int]:
    """Nới hai đầu dải theo hai nét bao dài, mỗi đầu không quá `most` px: gạch chéo hụt ở góc bồn."""
    drawn = np.logical_and(*(rim.any(axis=0) for rim in rims))
    for _ in range(most):
        left -= bool(left > 0 and drawn[left - 1])
        right += bool(right < len(drawn) and drawn[min(right, len(drawn) - 1)])
    return left, right


def _bands(hatch: NDArray[np.uint8], faint: Mask, outline: Mask, mm_per_px: float) -> list[tuple[int, int, int, int]]:
    """Dải gạch chéo nằm ngang `(trên, dưới, trái, phải)` thưa mực, có nét bao hay mặt tường ở cả hai mép dài.

    Bồn hình chữ L: ở góc, mép trong của khúc này là lòng khúc kia nên không có nét, gạch chéo chạy tiếp qua mép."""
    run, width = round(_CORE_MM / mm_per_px), max(3, round(_WIDTH_MM[0] / mm_per_px))
    opened = cv2.morphologyEx(hatch, cv2.MORPH_OPEN, np.ones((width, run), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=4)
    reach = max(2, round(_EDGE_MM / mm_per_px))
    found = []
    for x, y, w, h, area in stats[1:].tolist():
        if h * mm_per_px > _WIDTH_MM[1] or w < _SLIM * h or area < _EDGE_MIN * w * h:
            continue
        if faint[y : y + h, x : x + w].mean() > _SOLID_MAX:
            continue
        beyond = (slice(max(0, y - 2 * reach), max(0, y - reach)), slice(y + h + reach, y + h + 2 * reach))
        rims = [outline[max(0, edge - reach) : edge + reach] for edge in (y, y + h)]
        if not all(_edged(rim[:, x : x + w], hatch[rows, x : x + w]) for rim, rows in zip(rims, beyond, strict=True)):
            continue
        left, right = _full_length(rims, x, x + w, h)
        if (right - left) * mm_per_px >= _LENGTH_MM:
            found.append((y, y + h, left, right))
    return found


def _low(wall: Wall) -> bool:
    """Tường thấp không ô mở: lan can, rào, hay một mép bồn cây mà mô hình thấy được."""
    return wall.height_mm <= FENCE_MM and not wall.opening_ids


def _inside(wall: Wall, planter: Wall, width_mm: int) -> bool:
    """`wall` nằm gọn trong dải `planter` rộng thật `width_mm`, mỏng hơn hẳn dải."""
    body = shapely.LineString([(p.x, p.y) for p in (planter.centreline.start, planter.centreline.end)]).buffer(
        width_mm / 2 + _EDGE_MM, cap_style="square"
    )
    line = shapely.LineString([(p.x, p.y) for p in (wall.centreline.start, wall.centreline.end)])
    return wall.thickness_mm <= _SLIVER * width_mm and bool(body.contains(line))


def _known(walls: Sequence[Wall], shape: tuple[int, ...], mm_per_px: float) -> Mask:
    """Mặt nạ thân các tường."""
    out = np.zeros(shape, np.uint8)
    for wall in walls:
        ends = [(round(p.x / mm_per_px), round(p.y / mm_per_px)) for p in (wall.centreline.start, wall.centreline.end)]
        cv2.line(out, ends[0], ends[1], 1, round(wall.thickness_mm / mm_per_px) + 2 * _KNOWN_PAD_PX)
    return np.asarray(out > 0)


def _faces_out(wall: Wall, layer: SpatialLayer, width_mm: int) -> bool:
    """Có một mặt dài không nhìn vào phòng nào: bồn cây ở mép ban công, mép sân, không nằm giữa nhà."""
    a, b = wall.centreline.start, wall.centreline.end
    reach = width_mm / 2 + EXTERIOR_PROBE_MM
    dx, dy = (0, reach) if a.y == b.y else (reach, 0)
    x, y = (a.x + b.x) / 2, (a.y + b.y) / 2
    return not all(
        any(outline_contains(room.outline, x + sign * dx, y + sign * dy) for room in layer.rooms) for sign in (1, -1)
    )


def add_planters(
    layer: SpatialLayer, page: PageRaster | None, *, scaling: Scaling, level_id: str, clock: Clock
) -> SpatialLayer:
    """Lớp thêm các bồn cây dạng dải mà chưa tường nào phủ, thành tường thấp; không trang hay lớp chưa có tường → giữ.

    Mẩu tường thấp nằm trong lòng một bồn (mô hình chỉ thấy một mép) nhường chỗ cho cả bồn. `page` là trang gốc còn nét
    xám. shortcut: bảng bề dày chuẩn dừng ở 400 mm nên bồn rộng hơn dựng hẹp lại quanh tim của nó; đủ bề rộng khi FE
    nhận tường dày hơn.
    """
    if page is None or not layer.walls:
        return layer
    faint = page.gray < _FAINT_GRAY
    slivers = [wall for wall in layer.walls if _low(wall) and wall.thickness_mm <= _SLIVER_MM]
    solid = [wall for wall in layer.walls if wall not in slivers]
    known = _known(solid, page.gray.shape, scaling.build)
    hatch = _hatched(faint, scaling.build) * ~known
    outline = pen_ink(page) | _known(layer.walls, page.gray.shape, scaling.build)
    found: list[Wall] = []
    swallowed: dict[str, str] = {}
    """Mẩu tường bị bồn nuốt → bồn ấy, để phòng kề trỏ sang."""
    for axis, area, ink, edges in ((0, hatch, faint, outline), (1, hatch.T, faint.T, outline.T)):
        for top, bottom, left, right in _bands(np.ascontiguousarray(area), ink, edges, scaling.build):
            across, width = (top + bottom) / 2, scaling.mm(bottom - top)
            start, end = (scaling.point(*((across, at) if axis else (at, across))) for at in (left, right))
            thickness = max(size for size in STANDARD_THICKNESSES_MM if size <= width)
            wall = Wall(
                id=new_spatial_id("wall", clock),
                level_id=level_id,
                centreline=Segment(start=start, end=end),
                thickness_mm=thickness,
                detected_thickness_mm=thickness,
                height_mm=RAILING_MM,
                kind="partition",
                opening_ids=(),
                confidence=_CONFIDENCE,
                source="ai",
                reviewed=False,
            )
            if _faces_out(wall, layer, width):
                found.append(wall)
                swallowed |= {item.id: wall.id for item in slivers if _inside(item, wall, width)}
    rooms = [
        room.model_copy(update={"wall_ids": tuple(dict.fromkeys(swallowed.get(key, key) for key in room.wall_ids))})
        for room in layer.rooms
    ]
    walls = (*(wall for wall in layer.walls if wall.id not in swallowed), *found)
    return layer.model_copy(update={"walls": walls, "rooms": tuple(rooms)})
