"""Lan can của ban công có tên và số m² trên bản vẽ (NO-1233).

`edge_rails` tìm từng cặp nét thẳng ngang/dọc nên lỡ lan can chéo, cong, lan can một nét hay có trụ ở góc. Nhưng ban
công nào cũng là một vùng kín: đổ màu từ chữ tên ra tới nét viền, tường và hộp cửa thì được đúng nền ban công. Chỉ nhận
khi diện tích vùng khớp số m² in dưới tên, nên nét đứt làm màu tràn ra ngoài hay chặn ở nét trang trí đều bị bỏ. Cạnh
nào của vùng chưa có tường thì thành lan can. Hàm thuần, đơn vị px trang.
"""

import math
from collections.abc import Sequence
from itertools import pairwise
from typing import Final

import cv2
import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry.base import BaseGeometry

from apps.worker.pipeline_build.residual import PageRaster
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, TextPx, WallPx
from packages.vision.dimensions.areas import printed_areas
from packages.vision.dimensions.rooms import RoomLabel, match_room_label

__all__ = ["PEN_GRAY", "balcony_rails", "balcony_regions"]

Mask = NDArray[np.bool_]
type _XY = tuple[float, ...]

PEN_GRAY: Final = 160
"""Nét bút mảnh 1 px của lan can (`edge_rails`): bị khử răng cưa nên nhạt hơn mực đậm, vẫn đậm hơn gạch lát."""
_AREA_SLACK: Final = 0.12
"""Lệch cho phép giữa vùng đổ màu và số m² in (100 căn thực tế: 100/102 ban công lệch dưới mức này)."""
_THICK_MM: Final = 100.0
_SCRAP_MM: Final = 60.0
"""Tường mô hình mỏng hơn là mảnh vụn bám dọc nét."""
_BEND_MM: Final = 40.0
"""Đường viền đơn giản hoá tới sai số này: lan can cong thành dãy dây ngắn."""
_REACH_MM: Final = 200.0
"""Viền cách thân tường hay hộp ô mở ≤ ngần này là cạnh nhà, không phải lan can."""
_RUN_MIN_MM: Final = 300.0
_DOOR_MIN_MM: Final = 600.0
_CONFIDENCE: Final = 0.5
_TEXT_PAD_PX: Final = 3
_PROBES: Final = (0.1, 0.3, 0.5, 0.7, 0.9)
"""Chỗ xét dọc một cạnh viền."""


def _outline(region: Mask) -> shapely.Polygon | None:
    """Viền ngoài của vùng, lấp mọi lỗ (chữ, chậu cây)."""
    grown = cv2.dilate(region.astype(np.uint8), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(grown, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ring = max(contours, key=cv2.contourArea)[:, 0, :]
    return shapely.Polygon(ring) if len(ring) > 3 else None


def _at(cells: NDArray[np.int32], x: float, y: float) -> int:
    """Số vùng ở điểm `(x, y)`; 0 = trên nét hay ngoài trang."""
    row, col = round(y), round(x)
    return int(cells[row, col]) if 0 <= row < cells.shape[0] and 0 <= col < cells.shape[1] else 0


def _indoors(
    cells: NDArray[np.int32], rooms: frozenset[int], start: Sequence[float], end: Sequence[float], reach: float
) -> bool:
    """Quá nửa đoạn viền có phòng có tên ngay bên kia nét: đó là cửa lùa hay vách mà mô hình không thấy (tt021)."""
    length = math.dist(start, end)
    side = (end[1] - start[1]) / length * reach, (start[0] - end[0]) / length * reach  # ra ngoài: viền đi ngược chiều
    hits = 0
    for share in _PROBES:
        x, y = start[0] + (end[0] - start[0]) * share, start[1] + (end[1] - start[1]) * share
        hits += any(_at(cells, x + side[0] * far, y + side[1] * far) in rooms for far in (0.5, 1.0, 2.0))
    return hits > len(_PROBES) / 2


def _filled(ink: Mask, start: _XY, end: _XY, reach: float) -> bool:
    """Quá nửa dải sát đoạn viền, về một phía, là mực: thân tường hay trụ tô đặc, không phải cửa."""
    length = math.dist(start, end)
    normal = np.array([end[1] - start[1], start[0] - end[0]]) / length * reach
    along = np.array(start) + np.outer(_PROBES, np.subtract(end, start))
    for side in (normal, -normal):
        spots = np.rint(along[:, None] + np.outer((0.3, 0.5, 0.7), side)).astype(int)
        cols, rows = (np.clip(spots[..., k], 0, ink.shape[1 - k] - 1) for k in (0, 1))
        if ink[rows, cols].mean() > 0.5:
            return True
    return False


def _cells(ink: Mask, boxes: Sequence[BoxPx], texts: Sequence[TextPx]) -> NDArray[np.int32]:
    """Số vùng của từng điểm trang khi nét bút và hộp ô mở ngăn màu; 0 = trên nét."""
    barrier = ink.astype(np.uint8)
    for box in boxes:
        barrier[_span(box, 0)] = 1
    barrier = np.asarray(cv2.dilate(barrier, np.ones((3, 3), np.uint8)), dtype=np.uint8)
    for text in texts:  # chữ in đè lên nền không ngăn màu
        barrier[_span(text.box, _TEXT_PAD_PX)] = 0
    return np.asarray(cv2.connectedComponents(1 - barrier, connectivity=4)[1], dtype=np.int32)


def _named(texts: Sequence[TextPx]) -> list[tuple[BoxPx, RoomLabel, float | None]]:
    """Tên phòng trên trang: hộp chữ, nhãn, số m² in kèm."""
    pairs = zip(texts, printed_areas(texts), strict=True)
    found = [(text.box, match_room_label(text.text), note and note[0]) for text, note in pairs]
    return [(box, label, m2) for box, label, m2 in found if label is not None]


def _region(cells: NDArray[np.int32], box: BoxPx, m2: float, mm_per_px: float) -> shapely.Polygon | None:
    """Nền ban công quanh chữ tên ở `box` (px); `None` khi diện tích lệch số in `m2`."""
    index = _at(cells, *_centre(box))
    cell = _outline(cells == index) if index else None
    if cell is None or abs(cell.area * (mm_per_px / 1000) ** 2 - m2) > _AREA_SLACK * m2:
        return None
    return cell


def balcony_regions(
    page: PageRaster | None, detections: Sequence[DetectionPx], texts: Sequence[TextPx], mm_per_px: float
) -> list[shapely.Polygon]:
    """Nền (mm, trong lòng nét viền) của mỗi ban công có tên mà diện tích khớp số m² in; `page`: trang gốc.

    Màu lan qua khe cửa sang phòng có tên khác (buồng thang ở mép sân thượng) thì nền ấy không phải của riêng ban công.
    """
    if page is None or page.gray.shape != page.walls.shape:
        return []
    names = _named(texts)
    notes = [(box, m2) for box, label, m2 in names if m2 and label.usage == "loggia"]
    if not notes:
        return []
    openings = [det.box for det in detections if det.label in ("door", "double_door", "window")]
    # Hộp gần vuông ôm cả cung cánh mở, không phải vật chắn.
    flat = [box for box in openings if max(_sides(box)) >= 2 * min(_sides(box))]
    cells = _cells((page.gray < PEN_GRAY) | page.walls, flat, texts)
    rooms = {_at(cells, *_centre(box)) for box, label, _ in names if label.usage != "loggia"}
    found = (_region(cells, box, m2, mm_per_px) for box, m2 in notes if _at(cells, *_centre(box)) not in rooms)
    return [shapely.transform(region, lambda px: px * mm_per_px) for region in found if region is not None]


def balcony_rails(
    ink: Mask,
    walls: Sequence[WallPx],
    boxes: Sequence[BoxPx],
    texts: Sequence[TextPx],
    mm_per_px: float,
    swings: Sequence[BoxPx] = (),
) -> tuple[list[WallPx], list[DetectionPx]]:
    """(Lan can, cửa bị bỏ sót) quanh mỗi ban công có tên kèm số m².

    `ink`: nét bút và tường; `boxes`: hộp ô mở dẹt trên tường. Viền ngăn ban công với một phòng có tên mà chưa có
    tường hay cửa nào là cửa lùa mô hình không thấy: thêm tường cho nó gắn vào kèm hộp cửa. `swings`: hộp gần vuông của
    cửa mở quay; cạnh bị hộp ấy phủ quá nửa chỉ thêm tường, vì cửa đã có.
    """
    names = _named(texts)
    notes = [(box, m2) for box, label, m2 in names if m2 and label.usage == "loggia"]
    if not notes:
        return [], []
    cells = _cells(ink, boxes, texts)
    # Phòng hở khe làm màu tràn ra tới mép trang thì vùng ấy là ngoài trời, không phải phòng (tt098).
    outdoors = {0, *np.unique(np.concatenate([cells[0], cells[-1], cells[:, 0], cells[:, -1]])).tolist()}
    rooms = frozenset(_at(cells, *_centre(box)) for box, label, _ in names if label.usage != "loggia").difference(
        outdoors
    )
    reach = _REACH_MM / mm_per_px
    # Mẩu mỏng hơn mọi tường, lan can là nét kính cửa lùa mô hình đọc nhầm, bước sau bỏ đi: không tính là đã có (tt061).
    house = shapely.union_all(
        [
            shapely.LineString([(w.start.x, w.start.y), (w.end.x, w.end.y)]).buffer(w.thickness_px / 2 + reach)
            for w in walls
            if (w.start.x, w.start.y) != (w.end.x, w.end.y) and w.thickness_px * mm_per_px >= _SCRAP_MM
        ]
        + [shapely.box(b.x_min, b.y_min, b.x_max, b.y_max).buffer(reach) for b in boxes]
    )
    hinged = shapely.union_all([shapely.box(b.x_min, b.y_min, b.x_max, b.y_max).buffer(reach) for b in swings])
    sheet = shapely.box(0, 0, ink.shape[1], ink.shape[0])  # ban công bị mép trang cắt: viền dừng ở mép
    shortest = _DOOR_MIN_MM / mm_per_px
    rails: list[WallPx] = []
    doors: list[DetectionPx] = []
    for box, m2 in notes:
        cell = _region(cells, box, m2, mm_per_px)
        if cell is None:
            continue
        half = _THICK_MM / 2 / mm_per_px
        ring = cell.simplify(_BEND_MM / mm_per_px).buffer(half, join_style="mitre").intersection(sheet)
        outer: list[shapely.LineString] = []
        inner: list[shapely.LineString] = []
        rim = shapely.get_exterior_ring(shapely.orient_polygons(ring))
        for side in pairwise(shapely.get_coordinates(rim).tolist()):
            (inner if _indoors(cells, rooms, *side, reach) else outer).append(shapely.LineString(side))
        # Xét từng cạnh thẳng: ban công bốn phía là phòng thì cả viền là một vòng, hai đầu mút trùng nhau.
        for run in _runs(inner, house, shortest):
            for start, end in pairwise(run.simplify(_BEND_MM / mm_per_px).coords):
                (x0, x1), (y0, y1) = (sorted(ends) for ends in zip(start, end, strict=True))
                # Hộp cửa chỉ đứng ngang hay dọc.
                if min(x1 - x0, y1 - y0) > _BEND_MM / mm_per_px or math.dist(start, end) < shortest:
                    continue
                pad_x, pad_y = (0.0, half) if x1 - x0 > y1 - y0 else (half, 0.0)
                door = BoxPx(x_min=max(0.0, x0 - pad_x), y_min=max(0.0, y0 - pad_y), x_max=x1 + pad_x, y_max=y1 + pad_y)
                edge = shapely.LineString([start, end])
                if edge.intersection(hinged).length <= edge.length / 2 and not _filled(ink, start, end, reach):
                    doors.append(DetectionPx(label="door", box=door, confidence=_CONFIDENCE))
                rails.append(_rail(start, end, mm_per_px))
        for run in _runs(outer, house, _RUN_MIN_MM / mm_per_px):
            points = list(run.coords)
            if not run.is_closed:  # hai đầu bị cắt cách thân tường `_REACH_MM`: kéo trả lại
                points[0], points[-1] = _beyond(points[1], points[0], reach), _beyond(points[-2], points[-1], reach)
            rails += [_rail(a, b, mm_per_px) for a, b in pairwise(points)]
    return rails, doors


def _runs(sides: Sequence[shapely.LineString], house: BaseGeometry, shortest: float) -> list[shapely.LineString]:
    """Các đoạn liền của `sides` ngoài `house`, dài từ `shortest`."""
    free = shapely.line_merge(shapely.union_all(sides).difference(house))
    return [run for run in shapely.get_parts(free) if run.length >= shortest]


def _sides(box: BoxPx) -> _XY:
    """Rộng, cao của hộp."""
    return box.x_max - box.x_min, box.y_max - box.y_min


def _centre(box: BoxPx) -> _XY:
    """Tâm hộp."""
    return (box.x_min + box.x_max) / 2, (box.y_min + box.y_max) / 2


def _span(box: BoxPx, pad: int) -> tuple[slice, slice]:
    """Lát cắt (hàng, cột) của hộp nới `pad` px, không quét ngược khi hộp lấn mép trang."""
    return (
        slice(max(0, int(box.y_min) - pad), max(0, int(box.y_max) + pad + 1)),
        slice(max(0, int(box.x_min) - pad), max(0, int(box.x_max) + pad + 1)),
    )


def _beyond(back: _XY, tip: _XY, length: float) -> _XY:
    """Điểm cách `tip` một đoạn `length`, nối dài hướng `back` → `tip`."""
    scale = length / math.dist(back, tip)
    return tip[0] + (tip[0] - back[0]) * scale, tip[1] + (tip[1] - back[1]) * scale


def _rail(start: _XY, end: _XY, mm_per_px: float) -> WallPx:
    """Một đoạn lan can."""
    return WallPx(
        start=PointPx(x=max(0.0, start[0]), y=max(0.0, start[1])),
        end=PointPx(x=max(0.0, end[0]), y=max(0.0, end[1])),
        thickness_px=_THICK_MM / mm_per_px,
        confidence=_CONFIDENCE,
    )
