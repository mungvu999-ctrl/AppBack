"""Kết quả chồng tầng của từng cặp tầng và số đo cho luật nhóm X (NHA-11a, thiết kế §3 "Nhóm X").

Phần thuần của bước chồng tầng trong tác vụ `drawing_set.assemble`: hình dạng lưu ở `drawing_sets.building.stacking`
(khoá là `levelRef` của tầng trên), ô thang của một lớp, và số đo X-01/X-02/X-03 trên hai lớp tầng sau khi áp độ dời.
Độ dời theo quy ước của `packages.vision.stacking`: "dưới = trên + dịch", nên toạ độ tầng trên cộng `shift` là toạ độ
tầng dưới. Phép chồng (ảnh, FFT) nằm ở `packages/vision/stacking/floors.py`; ở đây chỉ shapely.
"""

from collections.abc import Iterable, Sequence
from typing import Final, Literal, NamedTuple

import shapely

from packages.domain.drawing_set.rules import RULES, RuleHit, x01_overhang, x02_support, x03_stairs, x06_shift
from packages.domain.spatial.model import DomainModel, Point, SpatialLayer, Wall

type Box = tuple[float, float, float, float]
"""Hộp (x0, y0, x1, y1) mm."""
type Shift = tuple[int, int]
type SupportBasis = Literal["loadBearing", "envelope"]

UNCHECKABLE: Final = ("X-04", "X-05")
"""X-04 cần bộ dò thang đếm bậc (NO-528); X-05 cần nhãn thông tầng mà lớp tầng không mang."""
SHIFT_RULES: Final = ("X-01", "X-02", "X-03")
"""Các luật cần độ dời tin được: X-06 vi phạm thì không kiểm, vì độ dời sai sẽ báo nhầm."""
_CLOSE_MM: Final = 150.0  # khe giữa hai phòng (bề dày tường) dưới mức này được lấp khi hợp đường bao
_SEGMENT_MM: Final = 100.0  # bước chia cạnh khi tìm điểm nhô xa nhất (đỉnh lõm của tầng dưới không nằm ở đỉnh)


class StackConflict(DomainModel):
    """Một đầu mối độc lập chỉ chỗ khác xa đáp án (`StackResult.conflict`); trục nó không biết là `None`."""

    cue: str
    shift_mm: tuple[int | None, int | None]


class FloorStack(DomainModel):
    """Kết quả chồng tầng trên lên tầng dưới liền kề, lưu ở `building.stacking[<levelRef tầng trên>]`.

    `revisions`: `revision` tài liệu tầng dưới, tầng trên lúc tính — cả hai (và `lower_ref`) không đổi thì lượt quét
    sau bỏ qua cặp. `shift_mm` `None` = không trả lời (thiếu tường, khung quá lớn). `hits`: vi phạm nhóm X;
    `unchecked`: mã nhóm X chưa kiểm được ở lượt này (thiếu dữ liệu hay độ dời chưa tin). `support_basis`: loại tường
    tầng trên X-02 đã xét (`envelope` = tầng trên không có tường chịu lực); `None` khi X-02 không đo. `error`: tên lỗi
    khi phép tính của cặp hỏng — mục đánh dấu hỏng chỉ được tính lại khi `revisions` đổi.
    """

    lower_ref: str
    revisions: tuple[int, int]
    shift_mm: tuple[int, int] | None
    confidence: float
    basis: Literal["mask", "ink"] | None
    conflict: tuple[StackConflict, ...] = ()
    hits: tuple[RuleHit, ...] = ()
    unchecked: tuple[str, ...] = ()
    support_basis: SupportBasis | None = None
    error: str | None = None

    @property
    def trusted(self) -> bool:
        """Độ dời dùng được làm căn ban đầu của tầng trên: có trả lời và không vi phạm X-06 (thiết kế §3, X-06)."""
        return self.shift_mm is not None and not any(hit.code == "X-06" for hit in self.hits)


class PairCheck(NamedTuple):
    """Kết quả luật nhóm X của một cặp: vi phạm, mã chưa kiểm được, loại tường X-02 đã xét (`None` khi không đo)."""

    hits: tuple[RuleHit, ...]
    unchecked: tuple[str, ...]
    support_basis: SupportBasis | None


def _bbox(points: Iterable[Point]) -> Box:
    """Hộp bao của các điểm."""
    xs, ys = zip(*((float(p.x), float(p.y)) for p in points), strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def stair_boxes(layer: SpatialLayer) -> tuple[Box, ...]:
    """Ô thang của tầng: khung các phòng `stairwell`; tầng không có phòng thang thì khung các đồ `stair`.

    Không gộp hai nguồn: đồ thang nằm trong buồng thang sẽ thành hai ô cho một cầu thang.
    """
    wells = tuple(_bbox(room.outline) for room in layer.rooms if room.usage == "stairwell")
    if wells:
        return wells
    return tuple(
        _bbox((item.bounding_box.min, item.bounding_box.max)) for item in layer.furniture if item.kind == "stair"
    )


def _outline(layer: SpatialLayer, shift: Shift) -> shapely.Geometry | None:
    """Đường bao tầng: hợp các phòng (dời `shift`), lấp khe tường; `None` khi không còn phòng nào có diện tích."""
    dx, dy = shift
    rooms = [shapely.make_valid(shapely.Polygon([(p.x + dx, p.y + dy) for p in room.outline])) for room in layer.rooms]
    polygons = [room for room in rooms if room.area > 0]
    if not polygons:
        return None
    grown = shapely.union_all(polygons).buffer(_CLOSE_MM, join_style="mitre")
    return grown.buffer(-_CLOSE_MM, join_style="mitre")


def overhang_mm(lower: SpatialLayer, upper: SpatialLayer, shift: Shift) -> int | None:
    """X-01: bề sâu lớn nhất (mm) phần đường bao tầng trên nhô ra ngoài đường bao tầng dưới; `None` khi thiếu phòng."""
    below, above = _outline(lower, (0, 0)), _outline(upper, shift)
    if below is None or above is None:
        return None
    outside = shapely.segmentize(shapely.difference(above, below), _SEGMENT_MM)
    points = shapely.points(shapely.get_coordinates(outside))
    return round(float(shapely.distance(points, below).max(initial=0.0)))


def _lines(walls: Sequence[Wall], shift: Shift) -> shapely.MultiLineString:
    """Đường tâm các tường, dời `shift`."""
    dx, dy = shift
    return shapely.MultiLineString(
        [
            [(w.centreline.start.x + dx, w.centreline.start.y + dy), (w.centreline.end.x + dx, w.centreline.end.y + dy)]
            for w in walls
        ]
    )


def support(lower: SpatialLayer, upper: SpatialLayer, shift: Shift) -> tuple[int, SupportBasis] | None:
    """X-02: % chiều dài tường chịu lực tầng trên có tường tầng dưới trong 150 mm, kèm loại tường đã xét.

    Xét tường `loadBearing` của tầng trên; tầng trên không có tường chịu lực (pipeline thường chỉ phân tường bao/vách)
    thì xét tường bao `envelope`. `None` khi không có tường nào để xét hay tầng dưới không có tường.
    Lớp tầng không có cột, nên "gối đỡ" chỉ là tường dưới.
    """
    basis: SupportBasis = "loadBearing"
    bearing = [wall for wall in upper.walls if wall.kind == basis]
    if not bearing:
        basis = "envelope"
        bearing = [wall for wall in upper.walls if wall.kind == basis]
    if not bearing or not lower.walls:
        return None
    above = _lines(bearing, shift)
    if above.length == 0:  # mô hình cấm tường dài 0, nhưng chia cho 0 ở đây sẽ làm hỏng cả cặp
        return None
    under = _lines(lower.walls, (0, 0)).buffer(RULES["X-02"].tolerance or 0)
    return round(100 * above.intersection(under).length / above.length), basis


def _iou(a: Box, b: Box) -> float:
    """IoU hai hộp (x0, y0, x1, y1)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def stair_iou(lower: SpatialLayer, upper: SpatialLayer, shift: Shift) -> float | None:
    """X-03: IoU tệ nhất trong các thang tầng trên (đã dời), mỗi thang so với thang tầng dưới khớp nhất; 2 chữ số.

    `None` khi một trong hai tầng không có thang (tầng trên cùng thường không có): luật không áp dụng.
    """
    below, above = stair_boxes(lower), stair_boxes(upper)
    if not below or not above:
        return None
    dx, dy = shift
    moved = [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in above]
    return round(min(max(_iou(box, other) for other in below) for box in moved), 2)


def check_pair(
    refs: Sequence[str],
    lower: SpatialLayer,
    upper: SpatialLayer,
    shift: Shift | None,
    confidence: float,
    *,
    conflicts: int,
) -> PairCheck:
    """Luật nhóm X của một cặp tầng → `PairCheck`. `refs`: `levelRef` tầng dưới, tầng trên.

    X-06 trước: không có độ dời, độ tin < 0,7 hay có xung đột thì chỉ báo X-06, còn X-01…X-03 vào danh sách chưa kiểm.
    Độ dời tin được thì mỗi luật đo được mới kiểm; luật thiếu dữ liệu (không phòng, không tường, không thang) vào danh
    sách chưa kiểm. X-04, X-05 luôn chưa kiểm được.
    """
    trust = x06_shift(refs, 0.0 if shift is None else confidence, conflicts)
    if shift is None or trust is not None:
        return PairCheck((trust,) if trust is not None else (), (*SHIFT_RULES, *UNCHECKABLE), None)
    depth, held, iou = overhang_mm(lower, upper, shift), support(lower, upper, shift), stair_iou(lower, upper, shift)
    found = (
        None if depth is None else x01_overhang(refs, depth),
        None if held is None else x02_support(refs, *held),
        None if iou is None else x03_stairs(refs, iou),
    )
    missing = tuple(code for code, value in zip(SHIFT_RULES, (depth, held, iou), strict=True) if value is None)
    hits = tuple(hit for hit in found if hit is not None)
    return PairCheck(hits, (*missing, *UNCHECKABLE), None if held is None else held[1])
