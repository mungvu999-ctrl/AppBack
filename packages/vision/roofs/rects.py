"""Đường bao phòng → đường bao mái → các chữ nhật mái (NHA-02, thiết kế §2.C Câu 5 bước 1-5).

Pascal chỉ lưu được mặt mái chữ nhật, nên đường bao vuông góc (L/T/U) được phủ bằng các chữ nhật cực đại chồng nhau;
hình không phủ được thì trả mã từ chối để hỏi người dùng vẽ tay. Nằm ở `packages/vision` vì cần shapely. Chưa nối vào
luồng nào; nơi dùng đầu tiên là NHA-07a.
"""

import itertools
import math
from collections.abc import Iterable, Sequence
from typing import Final, Literal

import shapely
from shapely import affinity
from shapely.geometry.base import BaseGeometry

from packages.domain.spatial.model import ROOF_NODES_MAX
from packages.domain.spatial.roof_build import RoofRect, RoofRects

type XY = tuple[float, float]
type WallLine = tuple[XY, XY, float]
"""Tường: hai đầu tim và bề dày (mm)."""
type RoofRefusal = Literal["no_rooms", "split", "hole", "poor_fit", "complex", "unwalled"]
type _Box = tuple[float, float, float, float]  # (u0, v0, u1, v1) trong khung trục chính

_CLOSE_MM: Final = 150.0  # khép khe còn lại giữa hai phòng khi tường trong dày hơn tường ngoài (khe tới 300 mm)
_SIMPLIFY_MM: Final = 10.0
_NEAR_RECT: Final = 0.96  # diện tích / khung bao; đúng ngưỡng công cụ mái của Pascal (`roof-footprint.ts:81`)
_SNAP_MM: Final = 100.0  # hai đường lưới gần hơn mức này là một: toạ độ phòng lệch vài mm không đẻ thêm mặt mái
_MAX_VERTICES: Final = 500  # `_main_axis_deg` bậc hai theo số đỉnh (4 nghìn đỉnh: 2,4 s); phòng thật có vài chục
# Tổng số đỉnh mọi phòng của một tầng mà `_footprint` nhận (NO-610): tầng thật vài chục phòng x vài chục đỉnh. Kiểm
# trước `make_valid`/`union_all`/`buffer` vì tác vụ ráp gọi trong lúc giữ khoá; quá trần thì từ chối `complex`.
_MAX_ROOM_VERTICES: Final = 10 * _MAX_VERTICES
_MAX_LINES: Final = 8  # mỗi trục; chữ U cần 4. Quá mức này là hình răng cưa, không ghép chữ nhật nổi
_MAX_RECTS: Final = ROOF_NODES_MAX - 1
_MAX_MISFIT: Final = 0.02  # phần phủ thiếu, và phần phủ thừa, so với diện tích đường bao
_INSIDE: Final = 0.5 + 1e-6  # ô lưới bị cạnh chéo cắt đúng một nửa không tính là nằm trong
# Hộp chỉ thò khỏi một hộp khác tới mức này mỗi phía là bậc nhỏ, không phải cánh (NO-760). Bằng khe `_CLOSE_MM` khép
# (nhiễu bề dày tường); NHA-52 đo trên tầng thật: mọi mẫu dưới mức này là bậc tường, từ 300 mm đã có mấu thật.
_STEP_MM: Final = 2 * _CLOSE_MM
_SQUARE_DEG: Final = 1.0  # trục chính lệch trục bản vẽ tới mức này vẫn dựng tấm bằng thẳng trục
_WALL_SLACK_MM: Final = 50.0  # đường bao mái lệch mép tường tới mức này vẫn là nằm trên tường
# Nhà hở: phòng có hơn 75 % phần viền ngoài không có tường là phòng tràn ra trời (lô gia, hiên), không phải nhà. Đo trên
# 22 tầng hở của 8 căn (changes/VIEW-FRAMES.md): phòng tràn 94-96 %, phòng thật nhiều nhất 58 %.
_SPILL_SHARE: Final = 0.75
_WALLED_MIN: Final = 0.95  # viền mái phải bám tường từ 95 %: tầng đúng 96-100 %, tầng có phòng tràn tới 90 %


def roof_outline(rooms_mm: Sequence[Sequence[XY]], grow_mm: float) -> tuple[XY, ...] | RoofRefusal:
    """Đường bao phần nhà mà mái che: hợp các phòng, nới ra `grow_mm` (nửa bề dày tường ngoài), lấy biên ngoài.

    Lấy từ phòng chứ không từ tường để tường rào và tường chắn sân thượng không lọt vào. Nơi gọi tự bỏ phòng không có
    mái (loggia, sân thượng, ban công). Từ chối khi không còn phòng nào có diện tích, khi các phòng rời thành nhiều
    khối, khi đường bao có lỗ (sân trong, giếng trời), hoặc khi các phòng quá `_MAX_ROOM_VERTICES` đỉnh (`complex`).
    Phòng tự cắt được sửa bằng `make_valid`, giữ đủ các múi. `grow_mm` âm là lỗi của nơi gọi.
    """
    closed = _footprint(rooms_mm, grow_mm)
    if isinstance(closed, str):
        return closed
    if not isinstance(closed, shapely.Polygon):
        return "split"
    if closed.interiors:
        return "hole"
    return tuple((float(x), float(y)) for x, y in closed.exterior.coords[:-1])


def walled_outline(
    rooms_mm: Sequence[Sequence[XY]], grow_mm: float, walls: Sequence[WallLine]
) -> tuple[XY, ...] | RoofRefusal:
    """`roof_outline` cho tầng mà tường bao báo hở (M-15): chỉ nhận đường bao nằm trên tường.

    Một khe cửa hở không làm sai đường bao, nhưng phòng không có tường chắn thì tràn ra ngoài nhà. Bỏ các phòng tràn
    (`_SPILL_SHARE`), rồi từ chối `unwalled` khi đường bao còn lại bám tường dưới `_WALLED_MIN`.
    """
    whole = _footprint(rooms_mm, grow_mm)
    if isinstance(whole, str):
        return whole
    reach = grow_mm + _WALL_SLACK_MM
    walled = shapely.union_all(
        [shapely.LineString([a, b]).buffer(max(thickness / 2, grow_mm) + reach) for a, b, thickness in walls]
    )
    kept = []
    for outline in rooms_mm:
        if len(outline) < 3:
            continue
        around = shapely.make_valid(shapely.Polygon(outline)).buffer(reach, join_style="mitre")
        outer = whole.boundary.intersection(around)
        if outer.difference(walled).length <= _SPILL_SHARE * outer.length:
            kept.append(outline)
    if not kept:
        return "unwalled"
    found = roof_outline(kept, grow_mm)
    if isinstance(found, str):
        return found
    edge = shapely.LinearRing(found)
    return found if edge.intersection(walled).length >= _WALLED_MIN * edge.length else "unwalled"


def _footprint(rooms_mm: Sequence[Sequence[XY]], grow_mm: float) -> BaseGeometry | Literal["no_rooms", "complex"]:
    """Hợp các phòng nới ra `grow_mm`, khép khe giữa hai phòng, đơn giản hoá; `no_rooms` khi không phòng nào có diện
    tích, `complex` khi tổng số đỉnh quá `_MAX_ROOM_VERTICES` (kiểm trước mọi phép tính của shapely, NO-610).

    Có thể là nhiều khối hay có lỗ: nơi gọi tự quyết. `grow_mm` âm là lỗi của nơi gọi (`ValueError`).
    """
    if grow_mm < 0:
        raise ValueError(f"grow_mm phải không âm, nhận {grow_mm}")
    if sum(len(outline) for outline in rooms_mm) > _MAX_ROOM_VERTICES:
        return "complex"
    rooms = [shapely.make_valid(shapely.Polygon(outline)) for outline in rooms_mm if len(outline) >= 3]
    polygons = [room for room in rooms if room.area > 0]
    if not polygons:
        return "no_rooms"
    grown = shapely.union_all(polygons).buffer(grow_mm + _CLOSE_MM, join_style="mitre")
    return shapely.normalize(grown.buffer(-_CLOSE_MM, join_style="mitre")).simplify(_SIMPLIFY_MM)


def lower_outline(
    lower_mm: Sequence[Sequence[XY]],
    lower_grow_mm: float,
    upper_mm: Sequence[Sequence[XY]],
    upper_grow_mm: float,
    shift_mm: tuple[int, int],
    min_depth_mm: float,
) -> tuple[XY, ...] | RoofRefusal | None:
    """Đường bao mái tầng thấp (NHA-12): phần tầng dưới không bị tầng trên phủ, sau khi dời tầng trên `shift_mm`.

    Quy ước dời của `packages.vision.stacking`: "dưới = trên + dịch". Mọi chỗ hẹp hơn `min_depth_mm` (ngưỡng M-14)
    bị bỏ bằng phép mở hình (buffer âm rồi dương, cắt lại trong phần hở), nên mép lệch vài cm giữa hai tầng không thành
    mái. `None` = không còn phần hở nào. Từ chối: một trong hai tầng không có phòng (`no_rooms`) hay quá trần đỉnh
    (`complex`), phần hở rời thành nhiều khối (`split`, mỗi khối một mái — chưa làm), hay có lỗ (`hole`).
    """
    lower, upper = _footprint(lower_mm, lower_grow_mm), _footprint(upper_mm, upper_grow_mm)
    if isinstance(lower, str):
        return lower
    if isinstance(upper, str):
        return upper
    uncovered = lower.difference(affinity.translate(upper, *shift_mm))
    half = min_depth_mm / 2
    opened = uncovered.buffer(-half, join_style="mitre").buffer(half, join_style="mitre").intersection(uncovered)
    pieces = shapely.get_parts(opened.simplify(_SIMPLIFY_MM))
    parts = [part for part in pieces if isinstance(part, shapely.Polygon) and part.area > 0]
    if not parts:
        return None
    if len(parts) > 1:
        return "split"
    if parts[0].interiors:
        return "hole"
    return tuple((float(x), float(y)) for x, y in shapely.normalize(parts[0]).exterior.coords[:-1])


def open_rects(
    rooms_mm: Sequence[Sequence[XY]], grow_mm: float, covers: Sequence[Sequence[XY]], min_depth_mm: float
) -> list[_Box]:
    """Các chữ nhật thẳng trục phủ phần nhà chưa bị `covers` (khối mái, phòng tầng trên) che (MAI-01): mái bằng còn lại
    quanh các khối dốc.

    Chỗ hẹp hơn `min_depth_mm` bị bỏ như `lower_outline`. Lỗ được lấp (tấm bằng nằm dưới khối dốc, không lộ ra). Phần
    không phủ nổi bằng chữ nhật hay nghiêng so với trục bị bỏ qua; không phòng → rỗng.
    """
    house = _footprint(rooms_mm, grow_mm)
    if isinstance(house, str):
        return []
    left = house.difference(shapely.union_all([shapely.make_valid(shapely.Polygon(cover)) for cover in covers]))
    half = min_depth_mm / 2
    opened = left.buffer(-half, join_style="mitre").buffer(half, join_style="mitre").intersection(left)
    out: list[_Box] = []
    for part in shapely.get_parts(opened.simplify(_SIMPLIFY_MM)):
        if not isinstance(part, shapely.Polygon) or part.area <= 0:
            continue
        found = roof_rects([(float(x), float(y)) for x, y in shapely.normalize(part).exterior.coords[:-1]])
        turn = None if isinstance(found, str) else round(found.angle_deg / 90)
        if isinstance(found, str) or turn is None or abs(found.angle_deg - 90 * turn) > _SQUARE_DEG:
            continue
        for rect in found.rects:
            x, y = rect.cx_mm, rect.cy_mm
            wide, tall = (rect.across_mm, rect.along_mm) if turn % 2 else (rect.along_mm, rect.across_mm)
            out.append((x - wide / 2, y - tall / 2, x + wide / 2, y + tall / 2))
    return out


def lower_excess_mm(lower_mm: Sequence[Sequence[XY]], upper_mm: Sequence[Sequence[XY]]) -> int | None:
    """Cạnh khung bao tầng dưới dài hơn cạnh cùng trục của tầng trên bao nhiêu mm (trục chênh nhất; âm = hẹp hơn).

    Không cần độ dời, nên dùng được cho gợi ý M-14 khi độ dời chưa tin (X-06). `None` khi một tầng không có phòng hay
    quá trần đỉnh (không đo được thì không gợi ý).
    """
    lower, upper = _footprint(lower_mm, 0), _footprint(upper_mm, 0)
    if isinstance(lower, str) or isinstance(upper, str):
        return None
    (lx0, ly0, lx1, ly1), (ux0, uy0, ux1, uy1) = lower.bounds, upper.bounds
    return round(max((lx1 - lx0) - (ux1 - ux0), (ly1 - ly0) - (uy1 - uy0)))


def mansard_band_mm(lower_mm: Sequence[XY], upper_mm: Sequence[XY]) -> float | None:
    """Bề rộng dải tầng dưới thò ra quanh tầng trên, đo trên khung bao theo trục chính của tầng trên: nửa phần chênh
    nhỏ hơn của hai cạnh. Đây là quãng ngang của sườn dốc Mansard (tường áp mái lùi vào đúng quãng đó).

    `None` khi dải hẹp hơn `_STEP_MM` ở một trục (chênh bề dày tường, không phải dải mái) hay đường bao hỏng.
    """
    if min(len(lower_mm), len(upper_mm)) < 3:
        return None
    angle = _main_axis_deg(upper_mm)
    lower, upper = (affinity.rotate(shapely.Polygon(mm), -angle, origin=(0, 0)).bounds for mm in (lower_mm, upper_mm))
    band = min((lower[2] - lower[0]) - (upper[2] - upper[0]), (lower[3] - lower[1]) - (upper[3] - upper[1])) / 2
    return band if band >= _STEP_MM else None


def inside_frame(room_mm: Sequence[XY], others_mm: Sequence[Sequence[XY]]) -> bool:
    """Phòng `room_mm` nằm trọn trong khung bao theo trục chính (bao định hướng nhỏ nhất, nới `_SNAP_MM`) của các
    phòng `others_mm`: lô gia lõm vào thân nhà, mái dốc phủ qua (NO-994). Không phòng nào khác → `False`."""
    points = [point for room in others_mm for point in room]
    if len(points) < 3 or len(room_mm) < 3:
        return False
    frame = shapely.oriented_envelope(shapely.MultiPoint(points)).buffer(_SNAP_MM, join_style="mitre")
    return bool(frame.covers(shapely.Polygon(room_mm)))


def _main_axis_deg(outline: Sequence[XY]) -> float:
    """Góc trục chính trong [-90, 90): hướng cạnh cho khung bao nhỏ nhất, cạnh dài của khung dọc trục.

    Chỉ thử hướng của chính các cạnh, như `fitRoofFootprint` của Pascal: khung bao nhỏ nhất của bao lồi có thể nằm chéo
    với một chữ L mảnh.
    """
    candidates: list[tuple[float, float]] = []
    for (x0, y0), (x1, y1) in itertools.pairwise([*outline, outline[0]]):
        angle = math.atan2(y1 - y0, x1 - x0)
        cos, sin = math.cos(angle), math.sin(angle)
        us = [x * cos + y * sin for x, y in outline]
        vs = [-x * sin + y * cos for x, y in outline]
        width, depth = max(us) - min(us), max(vs) - min(vs)
        # Tròn diện tích tới mm² và nới 1 µm: nhiễu số thực không đổi khung giữa hai hướng cho cùng một khung bao.
        candidates.append((round(width * depth), angle if width + 1e-3 >= depth else angle + math.pi / 2))
    degrees = round(math.degrees(min(candidates)[1]), 6)
    return (degrees + 90.0) % 180.0 - 90.0


def _lines(values: Iterable[float]) -> list[float]:
    """Các đường lưới: toạ độ đã sắp, gom những giá trị cách đầu nhóm không quá `_SNAP_MM`, mỗi nhóm lấy điểm giữa."""
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][0] <= _SNAP_MM:
            groups[-1][-1] = value
        else:
            groups.append([value, value])
    return [(low + high) / 2 for low, high in groups]


def _maximal_boxes(us: Sequence[float], vs: Sequence[float], framed: shapely.Polygon) -> list[_Box]:
    """Các chữ nhật cực đại `(u0, v0, u1, v1)` ghép từ ô lưới nằm trong đa giác, lớn trước.

    Cực đại để mỗi cánh xuyên hết thân: Pascal chỉ cắt mặt nhỏ ở phần nằm trong ruột mặt lớn (`roof-overlap.ts:50-56`),
    cánh thò vào nông thì đầu hồi của nó lộ ra giữa mái thân.
    """
    inside = [
        [
            framed.intersection(shapely.box(u0, v0, u1, v1)).area > _INSIDE * (u1 - u0) * (v1 - v0)
            for v0, v1 in itertools.pairwise(vs)
        ]
        for u0, u1 in itertools.pairwise(us)
    ]
    spans = [
        (i0, j0, i1, j1)
        for i0, i1 in itertools.combinations(range(len(us)), 2)
        for j0, j1 in itertools.combinations(range(len(vs)), 2)
        if all(inside[i][j] for i in range(i0, i1) for j in range(j0, j1))
    ]
    boxes = [
        (us[i0], vs[j0], us[i1], vs[j1])
        for i0, j0, i1, j1 in spans
        if not any(
            other != (i0, j0, i1, j1) and other[0] <= i0 and other[1] <= j0 and other[2] >= i1 and other[3] >= j1
            for other in spans
        )
    ]
    return sorted(boxes, key=lambda box: ((box[0] - box[2]) * (box[3] - box[1]), box))


def _fits(boxes: Sequence[_Box], framed: shapely.Polygon) -> bool:
    """Các hộp liền một khối (M-08) và phủ thiếu, phủ thừa đều không quá `_MAX_MISFIT` diện tích đường bao."""
    cover = shapely.union_all([shapely.box(*box) for box in boxes])
    # M-08: các mặt phải liền một khối; cổ hẹp hơn `_SNAP_MM` bị lưới nuốt, để lại hai khối rời mà vẫn phủ đủ 98 %.
    if not isinstance(cover, shapely.Polygon):
        return False
    return max(framed.difference(cover).area, cover.difference(framed).area) <= _MAX_MISFIT * framed.area


def _drop_steps(boxes: Sequence[_Box], framed: shapely.Polygon) -> list[_Box]:
    """Bỏ hộp chỉ thò khỏi một hộp còn giữ không quá `_STEP_MM` mỗi phía, xét hộp nhỏ trước (NO-760).

    Bậc 100-300 mm ở góc trong đẻ một hộp cực đại gần trùng hộp lớn: Pascal dựng nó thành mặt mái thừa, đỉnh lệch vài
    cm. Chỉ bỏ khi phần còn lại vẫn `_fits`, nên dải bậc để hở luôn nằm trong mức phủ thiếu cho phép.
    """
    kept = list(boxes)
    for box in reversed(boxes):
        rest = [other for other in kept if other != box]
        sticks_out = (max(o[0] - box[0], o[1] - box[1], box[2] - o[2], box[3] - o[3]) for o in rest)
        if min(sticks_out, default=math.inf) <= _STEP_MM and _fits(rest, framed):
            kept = rest
    return kept


def roof_rects(outline_mm: Sequence[XY]) -> RoofRects | RoofRefusal:
    """Các chữ nhật mái phủ đường bao, hoặc lý do không dựng được.

    Gần chữ nhật (>= 0,96 khung bao) → một mặt phủ cả khung. Còn lại → nắn cạnh về lưới hai trục rồi lấy các chữ nhật
    cực đại, bỏ hộp chỉ là bậc nhỏ (`_drop_steps`); từ chối `poor_fit` khi chúng phủ thiếu hoặc thừa quá 2 % diện tích
    đường bao (hình xiên, cong) hoặc không liền một khối (M-08), `complex` khi đường bao quá `_MAX_VERTICES` đỉnh
    (kiểm trước mọi phép tính: tác vụ ráp gọi hàm này trong lúc giữ khoá), lưới quá dày hoặc cần quá số mặt một mái
    chứa được.
    """
    if len(outline_mm) > _MAX_VERTICES:
        return "complex"
    polygon = shapely.Polygon(outline_mm) if len(outline_mm) >= 3 else shapely.Polygon()
    if polygon.is_empty or not polygon.is_valid:
        return "poor_fit"
    angle = _main_axis_deg(outline_mm)
    framed = affinity.rotate(polygon, -angle, origin=(0, 0))
    bounds = framed.bounds
    if polygon.area >= _NEAR_RECT * (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]):
        boxes = [bounds]
    else:
        corners = shapely.get_coordinates(framed)
        us, vs = _lines(corners[:, 0].tolist()), _lines(corners[:, 1].tolist())
        if max(len(us), len(vs)) > _MAX_LINES:
            return "complex"
        boxes = _drop_steps(_maximal_boxes(us, vs, framed), framed)
        if not _fits(boxes, framed):
            return "poor_fit"
        if len(boxes) > _MAX_RECTS:
            return "complex"

    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return RoofRects(
        angle,
        tuple(
            RoofRect(
                round((u0 + u1) / 2 * cos - (v0 + v1) / 2 * sin, 3) + 0.0,
                round((u0 + u1) / 2 * sin + (v0 + v1) / 2 * cos, 3) + 0.0,
                round(u1 - u0, 3),
                round(v1 - v0, 3),
            )
            for u0, v0, u1, v1 in boxes
        ),
    )
