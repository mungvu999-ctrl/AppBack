"""Chia lại phòng theo diện tích ghi trên bản vẽ ("S = 27,6 m²" dưới tên phòng), PHONG-01.

Tường cụt, cột, ô thông phòng rộng 3-4 m không có vách nên phép khép kín gộp nhiều phòng; phần hở dài bao nhiêu không
nói được đâu là ranh giới, còn diện tích ghi thì nói được. Mỗi nhãn có diện tích ghi mà vùng của nó lệch được thử lại
bằng đường ranh có thật (tim tường kéo dài, đường trục, mép thang); chỉ nhận vùng có thông thủy đúng số ghi. Không
vùng nào khớp thì giữ nguyên, không đoán. Hàm thuần, toạ độ mm.
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry.base import BaseGeometry
from shapely.ops import split

from apps.worker.pipeline_build.balcony_rails import PEN_GRAY
from apps.worker.pipeline_build.constants import MIN_ROOM_AREA_M2, ROOM_SNAP_MM
from apps.worker.pipeline_build.residual import INK_GRAY, PageRaster
from packages.domain.spatial import Wall

_FIT: Final = 0.025
_FIT_MIN_M2: Final = 0.12
"""Vùng khớp số ghi khi thông thủy lệch ≤ 2,5 % (≥ 0,12 m²: số ghi làm tròn 0,1 m², tim tường lệch 1-2 px)."""

_KEEP: Final = 0.05
"""Phòng chỉ có nhãn của chính nó và hụt số ghi ≤ 5 % thì giữ: khép qua khe rộng hụt vài phần trăm, còn vùng ghép với
phòng kề có khớp hơn cũng chỉ là tình cờ (anh13 T2: phòng khách 38,1 / 39,4 m² bị đổi lấy hành lang)."""

_EXACT: Final = 0.01
"""Vùng lệch số ghi ≤ 1 % luôn thắng vùng chỉ khớp trong `_FIT`."""

_OPEN_EDGE_MM: Final = 300.0
"""Hai phòng nối nhau khi cạnh chung không có tường/cửa dài ≥ 300 mm."""

_MAX_LINES: Final = 24
_MAX_LABELS: Final = 200
"""Trần việc (K18): mỗi nhãn thử ≤ 24 đường (một và từng cặp), mỗi tầng ≤ 200 nhãn ghi diện tích; xấu nhất (mọi nhãn
đều lệch) đo 0,3 s mỗi nhãn, tầng nhà thật thêm < 0,5 s."""

_MAX_FRESH: Final = 0.42
"""Vùng có quá 42 % chu vi là ranh mới không tường là ghép may rủi, không nhận. Đo 12 bộ: vùng đúng ≤ 0,38; bench-3d
`syn-can-ho-150` cắt nhầm sảnh 0,48."""

_MAX_PROVED: Final = 0.55
"""Trần đó khi mọi ranh mới đều có chứng cứ (`_proved`): sảnh góc nhà hở trọn hai mặt, ranh là hai đường trục."""

_AXIS_INSIDE: Final = 0.7
_AXIS_OUTSIDE: Final = 0.6
_AXIS_REACH_MM: Final = (300.0, 1000.0)
"""Đường trục: nét gạch chấm có mực ≥ 70 % phần không tường trong nhà và ≥ 60 % dải 300-1000 mm ở CẢ hai phía ngoài
tường (nét gióng kích thước chỉ ló một phía, gạch lát và mép đồ không ra ngoài nhà)."""

_SAME_LINE_MM: Final = 20.0

_INK_SHARE: Final = 0.45
_INK_BAND_MM: Final = 80.0
"""Vết cắt suy từ diện tích có nét vẽ làm chứng: một hàng px trong ±80 mm có mực trên ≥ 45 % chiều dài vết cắt."""

_RING_MM: Final = 1.0
"""Biên trùng nhau trong 1 mm (outline đã làm tròn)."""

_TIP_MM: Final = 300.0
"""Trục là ranh giữa hai nhãn khi có đầu tường cách đầu đoạn trục ≤ 300 mm: vách dừng ở đúng trục."""

_AXIS_PEN_PX: Final = 5
"""Bề rộng xoá một đường trục: nét 1-2 px cộng viền khử răng cưa hai bên."""
_FAINT_INK: Final = 225
"""Nhạt hơn mức này là nhiễu nén ảnh; nét cánh cửa nhạt nhất đã gặp 160-215 (bench f-01, nền vàng 246)."""
_BLACK_INK: Final = 90
"""Đen hơn mức này là nét cửa, tường; trục đỏ của bản vẽ cho mức xám khoảng 110."""
_AXIS_SHORT: Final = 0.08
"""Phía có số ghi được hụt tối đa 8 % sau khi cắt theo trục; hụt hơn là trục đi ngang qua chính phòng đó."""

_PASSES: Final = 3
"""Phòng chốt ở lượt trước thu hẹp miền của phòng kề nên nhãn chưa khớp được thử lại, tối đa 3 lượt."""

_GAPS: Final = 0.06
"""Cả vùng hở được hụt ≤ 6 % tổng số ghi: mỗi phòng làm tròn và lệch tim tường một ít (tt019, tt027 hụt 5 %)."""

_BACKED: Final = 0.6
"""Phần thừa không tên được giữ khi ≥ 60 % chu vi nằm trên tường/cửa hay phòng khác, không thì là khoảng ngoài nhà."""

_SHORT: Final = 0.1
"""Phòng hụt số ghi quá 10 % mới tìm mảnh ghép thêm: thông thủy đo từ tim tường thường hụt vài phần trăm."""
_EDGE_BAND_MM: Final = 75.0
"""Mặt nạ tường trong ±75 mm quanh cạnh chung là có tường ở đó."""
_PASSAGE: Final = 0.4
"""Lối thông hở ≥ 40 % cạnh chung; cửa trên vách ngăn chỉ hở một phần ba (ch-12: phòng tắm không ghi tên, 0,34)."""

_SLIM_MM: Final = 600.0
"""Lòng vùng không tên hẹp hơn 600 mm ở mọi chỗ thì không ai đứng được: không phải phòng (`without_leftovers`)."""
_OUTDOOR_MM: Final = 900.0
_NICHE_M2: Final = 5.0
"""Vùng không tên < 5 m² hở ra ngoài nhà ≥ 900 mm, không tường, không nét vẽ: hốc tường ngoài, không phải phòng. Vùng to
hơn thì giữ: thà thừa một phòng còn hơn mất một phòng thật chưa đọc được tên."""

_RIM_MM: Final = 300.0
"""Tim tường quanh nền ban công cách mép nền ≤ 300 mm (nửa tường nhà dày nhất, cộng nét vẽ)."""
_RAIL_HALF_MM: Final = 50.0
_JAGGED_MM: Final = 30.0
"""Viền nền đọc theo điểm ảnh nên răng cưa; làm thẳng trong ngần này."""
_REGION_SLACK: Final = 0.12
"""Phòng phủ thiếu nền ban công quá ngần này là phòng bị cắt."""
_REGION_SLIVER: Final = 0.05
"""Phòng thứ hai chiếm quá ngần này của nền là mảnh của ban công, không phải sai lệch mép tường."""

_CRUMB_MM: Final = 400.0
"""Phần thừa < `MIN_ROOM_AREA_M2` chỉ được bỏ khi hẹp hơn 400 mm (dải dư ngoài tim tường), không thì vùng không nhận."""


_FitCost = tuple[bool, bool, bool, int, float]
"""Giá của một vùng khớp, nhỏ thắng: ôm nhãn phòng khác, ranh là mép thang kéo quá thang, khớp lỏng, đồ đạc
ngược dấu `RoomSeed.pull`, độ dài ranh mới không tường (mm)."""


@dataclass(frozen=True, slots=True)
class RoomSeed:
    """Một nhãn tên phòng trên bản vẽ (mm).

    `text`: hộp chữ gồm cả dòng diện tích. `m2`: diện tích ghi, `None` = bản vẽ không ghi. `pull`: hai vùng khớp ngang
    nhau thì 1 = chọn vùng nhiều đồ đạc hơn (phòng khách, ngủ), -1 = ít hơn (sảnh, hành lang), 0 = không xét.
    """

    centre: shapely.Point
    text: shapely.Polygon
    m2: float | None
    pull: int = 0


@dataclass(frozen=True, slots=True)
class PlanMarks:
    """Thứ ngoài tường mà bản vẽ cho biết (mm): `closers` khe cửa đã khép (đo thông thủy như tường), `borders` đường
    ranh khác (mép thang), `seeds` nhãn, `things` tâm bàn, ghế, giường, tủ áo, `axes` đường trục (`grid_axes`),
    `doors` hộp ô mở mô hình thấy rõ, `wet` tâm thiết bị vệ sinh, `words` tâm mọi chữ,
    kể cả tên không nhận ra."""

    closers: Sequence[shapely.LineString]
    borders: Sequence[shapely.LineString]
    seeds: Sequence[RoomSeed]
    things: Sequence[shapely.Point]
    axes: Sequence[shapely.LineString] = ()
    doors: Sequence[shapely.Polygon] = ()
    wet: Sequence[shapely.Point] = ()
    words: Sequence[shapely.Point] = ()


@dataclass(frozen=True, slots=True)
class _Plan:
    """Phần cố định của một tầng khi chia lại: thân tường/cửa, tim tường (kéo dài như khi khép phòng), dấu trên bản vẽ,
    nửa bề dày tường dày (phân vị 75), trang."""

    bodies: np.ndarray
    tree: shapely.STRtree
    centrelines: Sequence[shapely.LineString]
    marks: PlanMarks
    half_mm: float
    page: PageRaster | None
    mm_per_px: float

    def solid(self, around: shapely.Polygon) -> BaseGeometry:
        """Thân tường và cửa quanh `around`."""
        return shapely.union_all(self.bodies[np.sort(self.tree.query(around, predicate="intersects"))])


@dataclass(frozen=True, slots=True)
class _Domain:
    """Miền đang chia lại quanh nhãn `seed`; `edges`: biên miền và tim tường nằm trong nó; `whole`: số ghi cả vùng
    hở quanh nhãn cộng lại đúng vùng đó (`_whole`), nên vết cắt suy từ số ghi không cần nét vẽ."""

    plan: _Plan
    shape: shapely.Polygon
    seed: RoomSeed
    m2: float
    solid: BaseGeometry
    edges: Sequence[BaseGeometry]
    whole: bool = False


def _tolerance(m2: float) -> float:
    """Sai số cho phép (m²) của vùng so với số ghi `m2`."""
    return max(_FIT * m2, _FIT_MIN_M2)


def _part_at(shape: BaseGeometry, point: shapely.Point) -> shapely.Polygon | None:
    """Mảnh đa giác của `shape` chứa `point`."""
    parts = (part for part in shapely.get_parts(shape) if isinstance(part, shapely.Polygon))
    return next((part for part in parts if part.contains(point)), None)


def _face(edges: Sequence[BaseGeometry], point: shapely.Point) -> shapely.Polygon | None:
    """Ô chứa `point` mà `edges` khép kín, bỏ lỗ; đầu tường cụt không thành cạnh ô."""
    cells = shapely.polygonize(list(shapely.get_parts(shapely.union_all(list(edges)))))
    face = _part_at(shapely.GeometryCollection(cells), point)
    return None if face is None else shapely.Polygon(face.exterior)


def _direction(line: shapely.LineString) -> tuple[float, float]:
    """Vector đơn vị từ đầu tới cuối `line`."""
    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
    return (x1 - x0) / line.length, (y1 - y0) / line.length


def _border_lines(domain: _Domain) -> list[shapely.LineString]:
    """Đường ranh có thể cắt miền: đường thẳng chứa mỗi tim tường, đường trục, mép thang; bỏ đường trùng (lệch ≤
    `_SAME_LINE_MM` trong miền) và đường chỉ chạm biên; gần nhãn trước, tối đa `_MAX_LINES`."""
    inner, centre = domain.shape.buffer(-ROOM_SNAP_MM), domain.seed.centre
    x0, y0, x1, y1 = domain.shape.bounds
    reach = math.hypot(x1 - x0, y1 - y0) + ROOM_SNAP_MM
    found: list[shapely.LineString] = []
    for line in (*domain.plan.centrelines, *domain.plan.marks.axes, *domain.plan.marks.borders):
        ux, uy = _direction(line)
        ax, ay = line.coords[0]
        at = (centre.x - ax) * ux + (centre.y - ay) * uy
        far = shapely.LineString(
            [(ax + ux * (at - reach), ay + uy * (at - reach)), (ax + ux * (at + reach), ay + uy * (at + reach))]
        )
        same = (far.hausdorff_distance(o) for o in found)
        if far.intersects(inner) and all(gap > _SAME_LINE_MM for gap in same):
            found.append(far)
    return sorted(found, key=lambda line: line.distance(centre))[:_MAX_LINES]


def _domain(plan: _Plan, shape: shapely.Polygon, seed: RoomSeed, m2: float, *, whole: bool = False) -> _Domain:
    """Miền `shape` của nhãn `seed` ghi `m2`."""
    inner = shape.buffer(-2 * _RING_MM)
    edges = [shape.exterior, *(line for line in plan.centrelines if line.intersects(inner))]
    return _Domain(plan, shape, seed, m2, plan.solid(shape), edges, whole)


def _fit(
    domain: _Domain, cuts: Sequence[shapely.LineString], proved: Sequence[shapely.LineString] = ()
) -> tuple[_FitCost, shapely.Polygon] | None:
    """Phòng của nhãn khi thêm ranh `cuts` và giá của nó; `None` khi không đúng số ghi hay không nhận được (`_clean`).
    `proved`: vết cắt đã có chứng cứ riêng (tổng diện tích).

    Người vẽ đo tới trục hay tới mép vách kéo dài: thông thủy được phép dư tới nửa bề dày tường dọc biên không tường.
    """
    shape = _face([*domain.edges, *cuts], domain.seed.centre) if cuts else domain.shape
    m2, slack = domain.m2, _tolerance(domain.m2)
    if shape is None or shape.area / 1e6 < m2 - slack:
        return None
    over = _clear_m2(shape, domain.solid) - m2
    spare = shape.exterior.difference(domain.solid).length * domain.plan.half_mm / 1e6
    fresh = shape.exterior.difference(domain.shape.exterior.buffer(_RING_MM)).difference(domain.solid)
    if not -slack <= over <= slack + spare or fresh.length > _MAX_PROVED * shape.exterior.length:
        return None
    if not _clean(domain, shape, fresh):
        return None
    crossed = [cut for cut in cuts if _on_stairs(domain.plan, cut)]
    # Mép thang chỉ là chứng cứ khi còn vết cắt khác nằm trên đường trục (phòng góc cạnh thang).
    backed = (*proved, *crossed) if len(crossed) < len(cuts) else proved
    if fresh.length > _MAX_FRESH * shape.exterior.length and not _proved(domain.plan, fresh, backed):
        return None
    held = sum(bool(shape.contains(thing)) for thing in domain.plan.marks.things)
    loose = not -_EXACT * m2 <= over <= _EXACT * m2 + spare
    shared = any(seed is not domain.seed and shape.contains(seed.centre) for seed in domain.plan.marks.seeds)
    past = _past_stairs(domain.plan, fresh, cuts)
    return (shared, past, loose, -held * domain.seed.pull, float(fresh.length)), shape


def _proved(plan: _Plan, fresh: BaseGeometry, proved: Sequence[shapely.LineString]) -> bool:
    """Ranh mới `fresh` nằm trọn trên đường trục (lệch ≤ `_INK_BAND_MM`) hay vết cắt `proved`."""
    backed = shapely.union_all([*plan.marks.axes, *proved]).buffer(_INK_BAND_MM)
    return bool(fresh.difference(backed).length <= _OPEN_EDGE_MM)


def _on_stairs(plan: _Plan, cut: shapely.LineString) -> bool:
    """`cut` là một mép thang (`marks.borders`) kéo dài."""
    band = cut.buffer(_RING_MM)
    return any(band.contains(edge) for edge in plan.marks.borders)


def _past_stairs(plan: _Plan, fresh: BaseGeometry, cuts: Sequence[shapely.LineString]) -> bool:
    """Có vết cắt lấy từ mép thang mà ranh mới ngoài thang dài quá `_OPEN_EDGE_MM`: mép thang chỉ là ranh ở thang."""
    for cut in cuts:
        band = cut.buffer(_RING_MM)
        stairs = [edge.buffer(_RING_MM) for edge in plan.marks.borders if band.contains(edge)]
        if stairs and fresh.intersection(band).difference(shapely.union_all(stairs)).length > _OPEN_EDGE_MM:
            return True
    return False


def _clean(domain: _Domain, shape: shapely.Polygon, fresh: BaseGeometry) -> bool:
    """Ranh mới `fresh` không đi qua chữ của nhãn nào, `shape` không ôm nhãn khác có diện tích, không sót mảnh vụn."""
    for seed in domain.plan.marks.seeds:
        if fresh.intersects(seed.text) or (
            seed is not domain.seed and seed.m2 is not None and shape.contains(seed.centre)
        ):
            return False
    rest = shapely.get_parts(domain.shape.difference(shape))
    return all(part.area / 1e6 >= MIN_ROOM_AREA_M2 or part.buffer(-_CRUMB_MM / 2).is_empty for part in rest)


def _clear_m2(shape: BaseGeometry, solid: BaseGeometry) -> float:
    """Diện tích thông thủy (m²): `shape` trừ thân tường."""
    return float(shape.difference(solid).area) / 1e6


def _fit_lines(domain: _Domain) -> shapely.Polygon | None:
    """Vùng do không, một rồi hai đường ranh có thật cắt ra; ít đường hơn thắng, rồi giá nhỏ nhất. Vùng còn ôm nhãn
    phòng khác hay dựa vào mép thang kéo quá thang chỉ được nhận khi thêm đường cũng không có vùng nào sạch hơn."""
    lines = _border_lines(domain)
    fits: list[tuple[_FitCost, shapely.Polygon]] = []
    for size in (0, 1, 2):
        fits += [fit for cuts in itertools.combinations(lines, size) if (fit := _fit(domain, cuts)) is not None]
        if any(not (shared or past) for (shared, past, *_), _ in fits):
            break
    return min(fits, key=lambda item: item[0])[1] if fits else None


def _sums_up(marks: PlanMarks, shape: shapely.Polygon, clear_m2: float, gaps: float = 0.0) -> bool:
    """`shape` có ≥ 2 nhãn, nhãn nào cũng ghi diện tích và tổng đúng thông thủy (dãy khách-ăn-bếp chia hết), được hụt
    thêm tới `gaps` phần tổng."""
    printed = [seed.m2 for seed in marks.seeds if shape.contains(seed.centre)]
    known = [m2 for m2 in printed if m2 is not None]
    total = sum(known)
    short = max(gaps * total, _tolerance(total))
    return len(known) == len(printed) > 1 and -short <= clear_m2 - total <= _tolerance(total)


def _fit_area(domain: _Domain) -> shapely.Polygon | None:
    """Không đường ranh nào khớp: vết cắt thẳng theo hướng tường dài nhất, đặt đúng chỗ cho số ghi (`_solved_fits`).

    Cắt thẳng trong miền trước, không được thì trong từng nửa miền do một đường ranh có thật tách ra: sảnh và phòng
    khách chung một dải trước hành lang, sảnh giữa tường cụt và đường trục.
    """
    near = [line for line in domain.plan.centrelines if line.distance(domain.shape) <= ROOM_SNAP_MM]
    if not near:
        return None
    way = _direction(max(near, key=lambda line: line.length))
    fits = _solved_fits(domain, domain.shape, (), way)
    if not fits:
        for line in _border_lines(domain):
            half = _face([*domain.edges, line], domain.seed.centre)
            if half is not None and domain.m2 * 1e6 < half.area < domain.shape.area - 1:
                fits += _solved_fits(domain, half, (line,), way)
    return min(fits, key=lambda item: item[0])[1] if fits else None


def _solved_fits(
    domain: _Domain, shape: shapely.Polygon, cuts: tuple[shapely.LineString, ...], way: tuple[float, float]
) -> list[tuple[_FitCost, shapely.Polygon]]:
    """Các vùng khớp do vết cắt song song hay vuông góc `way` tách khỏi `shape` (phần miền sau `cuts`).

    Chỉ nhận khi có chứng cứ: tổng diện tích ghi khớp (`_Domain.whole`, `_sums_up`) hay có nét vẽ dọc vết cắt
    (`_inked`: mép thang, dầm, đường trục).
    """
    clear, (ux, uy) = shape.difference(domain.solid), way
    whole = domain.whole or _sums_up(domain.plan.marks, shape, clear.area / 1e6)
    fits: list[tuple[_FitCost, shapely.Polygon]] = []
    for toward in ((ux, uy), (-ux, -uy), (-uy, ux), (uy, -ux)):
        cut = _solved_cut(clear, domain.seed.centre, domain.m2, toward)
        if cut is None or not (whole or _inked(domain.plan, cut.intersection(clear))):
            continue
        # Phần thừa dưới một phòng: số ghi tròn hay OCR mất số lẻ ("5 m²" của 5,2), không phải hai phòng.
        fit = _fit(domain, [*cuts, cut], [*cuts, cut] if whole else ())
        if fit is not None and shape.area - fit[1].area >= MIN_ROOM_AREA_M2 * 1e6:
            fits.append(fit)
    return fits


def _solved_cut(
    clear: BaseGeometry, centre: shapely.Point, m2: float, way: tuple[float, float]
) -> shapely.LineString | None:
    """Đường vuông góc `way` sao cho mảnh thông thủy phía `centre` rộng đúng `m2` (chia đôi khoảng), hoặc `None`."""
    dx, dy = way
    reach = float(shapely.hausdorff_distance(centre, clear)) + ROOM_SNAP_MM
    low, high = 0.0, reach

    def cut_at(run: float) -> shapely.LineString:
        """Đường vuông góc `way` cách tâm nhãn `run` mm."""
        x, y = centre.x + dx * run, centre.y + dy * run
        return shapely.LineString([(x - dy * reach, y + dx * reach), (x + dy * reach, y - dx * reach)])

    def area_at(run: float) -> float:
        """Thông thủy (m²) của mảnh chứa nhãn, phía sau vết cắt `run`."""
        back = shapely.LineString(
            [(centre.x - dx * reach, centre.y - dy * reach), (centre.x + dx * run, centre.y + dy * run)]
        )
        part = _part_at(clear.intersection(back.buffer(reach, cap_style="flat")), centre)
        return 0.0 if part is None else part.area / 1e6

    if not area_at(low) < m2 < area_at(high):
        return None
    while high - low > 1:
        middle = (low + high) / 2
        low, high = (middle, high) if area_at(middle) < m2 else (low, middle)
    return cut_at(high)


def _inked(plan: _Plan, cut: BaseGeometry) -> bool:
    """Có nét vẽ (ngoài mặt nạ tường) chạy dọc `cut` trong ±`_INK_BAND_MM`; không có trang → `False`."""
    page = plan.page
    pieces = [part for part in shapely.get_parts(cut) if isinstance(part, shapely.LineString) and part.length > 0]
    if page is None or page.gray.shape != page.walls.shape or not pieces:
        return False
    piece = max(pieces, key=lambda part: part.length)
    ux, uy = _direction(piece)
    start = np.array(piece.coords[0]) / plan.mm_per_px
    steps = np.arange(max(1, round(piece.length / plan.mm_per_px)) + 1)
    half = round(_INK_BAND_MM / plan.mm_per_px)
    offsets = np.arange(-half, half + 1)
    cols = np.rint(start[0] + steps * ux - offsets[:, None] * uy).astype(int)
    rows = np.rint(start[1] + steps * uy + offsets[:, None] * ux).astype(int)
    inside = (cols >= 0) & (rows >= 0) & (cols < page.gray.shape[1]) & (rows < page.gray.shape[0])
    at = np.where(inside, rows, 0), np.where(inside, cols, 0)
    ink = inside & (page.gray[at] < INK_GRAY) & ~page.walls[at]
    return bool(ink.mean(axis=1).max() >= _INK_SHARE)


def _extended(line: shapely.LineString) -> shapely.LineString:
    """`line` kéo dài `ROOM_SNAP_MM` mỗi đầu, như khi khép phòng: đầu tường hụt góc vẫn thành cạnh ô."""
    ux, uy = (value * ROOM_SNAP_MM for value in _direction(line))
    (x0, y0), (x1, y1) = line.coords
    return shapely.LineString([(x0 - ux, y0 - uy), (x1 + ux, y1 + uy)])


def _plan(walls: Sequence[Wall], marks: PlanMarks, page: PageRaster | None, mm_per_px: float) -> _Plan:
    """Dựng `_Plan`; khe cửa dày bằng trung vị bề dày tường như khi FE đo thông thủy (`clear_area_m2`)."""
    lines = [
        shapely.LineString([(w.centreline.start.x, w.centreline.start.y), (w.centreline.end.x, w.centreline.end.y)])
        for w in walls
    ]
    thick = [wall.thickness_mm for wall in walls]
    bodies = np.array(
        [line.buffer(mm / 2, cap_style="flat") for line, mm in zip(lines, thick, strict=True)]
        + [line.buffer(float(np.median(thick)) / 2, cap_style="flat") for line in marks.closers],
        dtype=object,
    )
    half = float(np.percentile(thick, 75)) / 2
    return _Plan(bodies, shapely.STRtree(bodies), [*map(_extended, lines)], marks, half, page, mm_per_px)


def _open_neighbours(
    rooms: Sequence[shapely.Polygon], index: int, plan: _Plan, settled: Sequence[RoomSeed]
) -> shapely.Polygon:
    """Phòng `index` hợp các phòng kề chưa chốt nối với nó qua cạnh không tường (`_OPEN_EDGE_MM`)."""
    room = rooms[index]
    solid = plan.solid(room)
    joined = [room]
    for other in rooms:
        if other is room or other.distance(room) > _RING_MM or any(other.contains(seed.centre) for seed in settled):
            continue
        shared = room.exterior.intersection(other.exterior.buffer(_RING_MM))
        if shared.difference(solid).length >= _OPEN_EDGE_MM:
            joined.append(other)
    union = shapely.union_all(joined, grid_size=1.0)
    return union if isinstance(union, shapely.Polygon) and not union.interiors else room


def grid_axes(
    page: PageRaster | None, frame: tuple[float, float, float, float] | None, mm_per_px: float
) -> tuple[shapely.LineString, ...]:
    """Đường trục ngang, dọc (px) kẻ suốt mặt bằng và ló ra cả hai phía ngoài khung tường `frame` (px, `_axis_rows`).

    shortcut: chỉ trục song song cạnh ảnh; bản chụp nghiêng quá 1-2 px trên bề ngang nhà thì không thấy trục nào.
    """
    if page is None or page.gray.shape != page.walls.shape or frame is None:
        return ()
    x0, y0, x1, y1 = (max(0, round(value)) for value in frame)
    ink = (page.gray < INK_GRAY) & ~page.walls
    rows = _axis_rows(ink[y0 : y1 + 1], page.walls[y0 : y1 + 1], (x0, x1), mm_per_px)
    cols = _axis_rows(ink[:, x0 : x1 + 1].T, page.walls[:, x0 : x1 + 1].T, (y0, y1), mm_per_px)
    across = [shapely.LineString([(x0, y0 + row), (x1, y0 + row)]) for row in rows]
    return (*across, *(shapely.LineString([(x0 + col, y0), (x0 + col, y1)]) for col in cols))


def without_axes(page: PageRaster | None, axes: Sequence[shapely.LineString]) -> NDArray[np.uint8] | None:
    """Trang gốc chỉ còn mực (đen, xám, màu) và giấy, đã xoá `axes`: chỗ khe cửa còn nét nào là nét cửa thật.

    Nét đen trùng đường trục giữ lại: cánh cửa mở áp đúng trục (biet-thu-16x20 T2), còn trục vẽ xám hay màu.
    """
    if page is None:
        return None
    lines = np.zeros(page.gray.shape, np.uint8)
    for axis in axes:
        (x0, y0), (x1, y1) = axis.coords
        cv2.line(lines, (round(x0), round(y0)), (round(x1), round(y1)), 1, _AXIS_PEN_PX)
    drawn = (page.gray < _FAINT_INK) & ((lines == 0) | (page.gray < _BLACK_INK))
    return np.where(drawn, 0, 255).astype(np.uint8)


def _axis_rows(ink: np.ndarray, walls: np.ndarray, span: tuple[int, int], mm_per_px: float) -> list[float]:
    """Hàng giữa của mỗi đường trục trong `ink` (hàng = vị trí, cột = dọc nét); nhà chiếm cột `span`."""
    (low, high), (near, far) = span, (round(mm / mm_per_px) for mm in _AXIS_REACH_MM)
    if low - far < 0 or high + far > ink.shape[1] or low >= high:
        return []
    free = np.maximum((~walls[:, low:high]).sum(axis=1), 1)
    drawn = ink[:, low:high].sum(axis=1) / free >= _AXIS_INSIDE
    drawn &= ink[:, low - far : low - near].mean(axis=1) >= _AXIS_OUTSIDE
    drawn &= ink[:, high + near : high + far].mean(axis=1) >= _AXIS_OUTSIDE
    at = np.flatnonzero(drawn)
    return [float(run.mean()) for run in np.split(at, np.flatnonzero(np.diff(at) > 1) + 1) if run.size]


def fit_printed_areas(
    rooms: Sequence[shapely.Polygon],
    walls: Sequence[Wall],
    marks: PlanMarks,
    *,
    page: PageRaster | None,
    mm_per_px: float,
) -> list[shapely.Polygon]:
    """Phòng sau khi chia lại theo diện tích ghi; phòng đã khớp hay không có số ghi giữ nguyên đối tượng cũ.

    Mỗi lượt xét các nhãn chưa chốt (`_refit`), tối đa `_PASSES` lượt. Còn nhãn chưa chốt thì thêm `_PASSES` lượt tin
    tổng số ghi của cả vùng hở (bếp mở), số nhỏ trước: bếp, sảnh nằm gọn một góc, phòng khách nhận phần còn lại.
    """
    waiting = [(seed, seed.m2) for seed in marks.seeds if seed.m2 is not None][:_MAX_LABELS]
    if not waiting or not walls:
        return list(rooms)
    plan = _plan(walls, marks, page, mm_per_px)
    current, settled = list(rooms), list[RoomSeed]()
    for summed in (False, True):
        if summed:
            waiting.sort(key=lambda item: item[1])
        for _ in range(_PASSES):
            before = current
            left: list[tuple[RoomSeed, float]] = []
            for seed, m2 in waiting:
                fitted = _refit(current, seed, m2, plan, settled, summed=summed)
                if fitted is None:
                    left.append((seed, m2))
                    continue
                settled.append(seed)
                current = fitted
            waiting = left
            if current is before:
                break
    return current


def _whole(rooms: list[shapely.Polygon], index: int, plan: _Plan) -> bool:
    """Phòng `index` cùng mọi phòng kề qua cạnh hở có thông thủy đúng tổng số ghi: không thiếu, không thừa phòng nào."""
    around = _open_neighbours(rooms, index, plan, ())
    return _sums_up(plan.marks, around, _clear_m2(around, plan.solid(around)), _GAPS)


def _refit(
    rooms: list[shapely.Polygon], seed: RoomSeed, m2: float, plan: _Plan, settled: Sequence[RoomSeed], *, summed: bool
) -> list[shapely.Polygon] | None:
    """Phòng khi nhãn `seed` có vùng đúng `m2`: chính `rooms` khi phòng chứa nó đã đúng, `None` khi không vùng nào khớp.

    Miền chia lại là phòng chứa nhãn; phòng thiếu diện tích thì hợp với phòng kề qua cạnh hở (`_open_neighbours`).
    `summed`: lượt chỉ xét nhãn mà tổng số ghi của cả vùng hở là chứng cứ (`_whole`).
    """
    index = next((i for i, room in enumerate(rooms) if room.contains(seed.centre)), None)
    if index is None:
        return None
    room = rooms[index]
    clear = _clear_m2(room, plan.solid(room))
    others = [s for s in plan.marks.seeds if s is not seed and room.contains(s.centre)]
    shared = any(s.m2 is not None for s in others)
    short = _tolerance(m2) if others else max(_KEEP * m2, _FIT_MIN_M2)
    if not shared and -short <= clear - m2 <= _tolerance(m2):
        return rooms
    if summed and not _whole(rooms, index, plan):
        return None
    around = room if clear > m2 else _open_neighbours(rooms, index, plan, settled)
    domain = _domain(plan, around, seed, m2, whole=summed)
    shape = _fit_lines(domain) or _fit_area(domain)
    return None if shape is None else _carved(rooms, shape, plan)


def settle_balconies(
    rooms: Sequence[shapely.Polygon],
    walls: Sequence[Wall],
    marks: PlanMarks,
    regions: Sequence[shapely.Polygon],
) -> list[shapely.Polygon]:
    """Nền ban công đọc được trên trang (`balcony_regions`, mm) chưa thành đúng một phòng thì dựng lại từ nền ấy.

    Mép tường kéo dài hay vách ảo cắt ban công làm đôi thì mảnh không tên bị bỏ (tt007, tt080), còn `_refit` cắt bớt
    khi thông thủy lệch số ghi (tt046). Phòng không đổi giữ nguyên đối tượng.
    """
    settled = list(rooms)
    if not regions or not walls:
        return settled
    plan = _plan(walls, marks, None, 1.0)
    for region in regions:
        if any(region.contains(room) for room in settled):  # nền đã lấp lỗ: buồng thang đứng giữa sân thượng là phòng
            continue
        owners = [room for room in settled if room.intersection(region).area > _REGION_SLIVER * region.area]
        if len(owners) == 1 and region.difference(owners[0]).area <= _REGION_SLACK * region.area:
            continue
        settled = _carved(settled, _to_centrelines(region, plan), plan)
    return settled


def _to_centrelines(region: shapely.Polygon, plan: _Plan) -> shapely.Polygon:
    """`region` nới ra tới tim tường quanh nó; chỗ tường hở thì chỉ nới `_RAIL_HALF_MM`."""
    smooth = region.simplify(_JAGGED_MM)
    near, far = (smooth.buffer(mm, join_style="mitre") for mm in (_RAIL_HALF_MM, _RIM_MM))
    lines = [line for line in plan.centrelines if line.intersects(far)]
    corners = shapely.points(shapely.get_coordinates(near.exterior.simplify(_RAIL_HALF_MM)))
    # Ngăn các cạnh với nhau ở góc: hở một cạnh thì các cạnh khác vẫn tới tim tường.
    cuts = shapely.union_all(shapely.shortest_line(corners, far.exterior))
    edges = shapely.union_all([near.exterior, far.exterior, *lines, cuts])
    cells = shapely.get_parts(shapely.polygonize(list(shapely.get_parts(edges))))
    # Ô giữa mép nền và tim tường không chạm vòng ngoài; ô chạm là phần bên kia tường.
    inner = [cell for cell in cells if near.contains(cell.representative_point()) or not cell.intersects(far.exterior)]
    shape = _part_at(shapely.union_all([near, *inner], grid_size=1.0), region.representative_point())
    return near if shape is None else shapely.Polygon(shape.exterior)


def join_unnamed(
    rooms: Sequence[shapely.Polygon],
    walls: Sequence[Wall],
    marks: PlanMarks,
    *,
    page: PageRaster | None,
    mm_per_px: float,
) -> list[shapely.Polygon]:
    """Phòng hụt số ghi nhận lại mảnh không tên kề nó mà trên trang không có tường ngăn, khi hợp không quá số ghi.

    `_refit` cần vùng đúng số ghi và coi khe ngắn là cửa, nên hành lang bị khép ngang chỗ hẹp vẫn thành hai phòng
    (tt066, tt046). Đo 100 căn thực tế: 13 mảnh hợp vào không quá số ghi đều thuộc phòng ấy; mảnh của phòng khác đều
    làm quá gần 10 % trở lên. Ranh có cửa thật (`marks.doors`) hay chỉ hở một phần nhỏ (`_PASSAGE`) là vách phòng khác;
    mảnh có thiết bị vệ sinh chỉ về phòng cũng có (WC mất nhãn không thành một góc hành lang).
    Mỗi lượt ghép mảnh có cạnh hở dài nhất, tới khi đủ số ghi. Phòng không đổi giữ nguyên đối tượng cũ.
    """
    joined = list(rooms)
    if page is None or not walls:
        return joined
    plan = _plan(walls, marks, None, mm_per_px)
    named = shapely.MultiPoint([seed.centre for seed in marks.seeds])
    wet = shapely.MultiPoint(list(marks.wet))
    for seed in [seed for seed in marks.seeds if seed.m2 is not None][:_MAX_LABELS]:
        room = next((room for room in joined if room.contains(seed.centre)), None)
        if seed.m2 is None or room is None or len(shapely.get_parts(room.intersection(named))) > 1:
            continue
        while _clear_m2(room, plan.solid(room)) < (1 - _SHORT) * seed.m2:
            found: list[tuple[float, shapely.Polygon, shapely.Polygon]] = []
            for other in joined:
                if other is room or other.intersects(named):
                    continue
                if other.intersects(wet) and not room.intersects(wet):
                    continue
                gap = _way_through_mm(room, other, page, marks, mm_per_px)
                union = _closed_union(room, other) if gap else None
                if union is not None and _clear_m2(union, plan.solid(union)) <= seed.m2 + _tolerance(seed.m2):
                    found.append((gap, other, union))
            if not found:
                break
            _, other, union = max(found, key=lambda item: item[0])
            joined = [union if item is room else item for item in joined if item is not other]
            room = union
    return joined


def without_leftovers(
    rooms: Sequence[shapely.Polygon],
    walls: Sequence[Wall],
    marks: PlanMarks,
    *,
    page: PageRaster | None,
    mm_per_px: float,
) -> list[shapely.Polygon]:
    """Bỏ vùng không tên không thể là phòng: dải hẹp cắt ra từ phòng bên (`_SLIM_MM`) thì trả lại phòng có lối thông
    dài nhất, hốc tường ngoài nhà (`_OUTDOOR_MM`) thì bỏ hẳn. Hộp kỹ thuật có tường quanh nên giữ nguyên.

    Vùng có chữ, đồ đạc, thiết bị vệ sinh hay cầu thang không bao giờ là hốc tường. Phòng không đổi giữ
    nguyên đối tượng cũ.
    """
    kept = list(rooms)
    if page is None or not walls:
        return kept
    plan = _plan(walls, marks, None, mm_per_px)
    named = shapely.MultiPoint([seed.centre for seed in marks.seeds])
    used = shapely.union_all([*marks.things, *marks.wet, *marks.words, *marks.borders])
    drawn = page.walls | ((page.gray if page.raw is None else page.raw) < PEN_GRAY)
    waiting = [room for room in rooms if not room.intersects(named)]
    while waiting:
        piece = waiting.pop(0)
        others = [room for room in kept if room is not piece]
        if piece.difference(plan.solid(piece)).buffer(-_SLIM_MM / 2).is_empty:
            solid = plan.solid(piece)
            ways = [(_way_through_mm(room, piece, page, marks, mm_per_px, solid), room) for room in others]
            gap, owner = max(ways, key=lambda way: way[0], default=(0.0, piece))
            union = _closed_union(owner, piece) if gap else None
            if union is not None:
                kept, waiting = ([union if room is owner else room for room in group] for group in (others, waiting))
                continue
        if piece.area / 1e6 >= _NICHE_M2 or piece.intersects(used):
            continue
        near = [room for room in others if room.distance(piece) <= _EDGE_BAND_MM]
        shut = shapely.union_all([part.buffer(_EDGE_BAND_MM) for part in (*near, plan.solid(piece))])
        # Mép vùng có thể lệch nét tường hay lan can cả nửa bề dày tường, nên tìm nét trong ±`_RIM_MM`.
        if _unwalled_mm(piece.exterior.difference(shut), drawn, mm_per_px, _RIM_MM) >= _OUTDOOR_MM:
            kept = others
    return kept


def _way_through_mm(
    room: shapely.Polygon,
    other: shapely.Polygon,
    page: PageRaster,
    marks: PlanMarks,
    mm_per_px: float,
    solid: BaseGeometry | None = None,
) -> float:
    """Phần cạnh chung (mm) không có tường trên trang và ngoài thân tường `solid` của mô hình.

    0 khi hở quá ít hay có cửa thật: đó là vách phòng khác.
    """
    if other.distance(room) > _SAME_LINE_MM:
        return 0.0
    edge = room.exterior.intersection(other.exterior.buffer(_SAME_LINE_MM))
    gap = _unwalled_mm(edge if solid is None else edge.difference(solid), page.walls, mm_per_px)
    return 0.0 if gap < max(_OPEN_EDGE_MM, _PASSAGE * edge.length) or _has_door(edge, marks.doors) else gap


def _has_door(edge: BaseGeometry, doors: Sequence[shapely.Polygon]) -> bool:
    """Có hộp cửa nằm dọc `edge` (quá nửa hộp trong ±`_EDGE_BAND_MM`); cửa vuông góc chỉ chạm đầu cạnh thì không."""
    band = edge.buffer(_EDGE_BAND_MM)
    return any(door.intersection(band).area > door.area / 2 for door in doors)


def _closed_union(a: shapely.Polygon, b: shapely.Polygon) -> shapely.Polygon | None:
    """Hợp hai phòng kề, khép khe ≤ `_SAME_LINE_MM` do cạnh chung hơi lệch; `None` khi không thành một đa giác đặc."""
    union = (
        shapely.union_all([a, b]).buffer(_SAME_LINE_MM, join_style="mitre").buffer(-_SAME_LINE_MM, join_style="mitre")
    )
    return union if isinstance(union, shapely.Polygon) and not union.interiors else None


def _unwalled_mm(
    edge: BaseGeometry, walls: NDArray[np.bool_], mm_per_px: float, band_mm: float = _EDGE_BAND_MM
) -> float:
    """Chiều dài (mm) phần `edge` không có `walls` trong ±`band_mm`."""
    total = 0.0
    offsets = np.arange(-band_mm, band_mm + 1, mm_per_px)
    for part in shapely.get_parts(edge):
        for start, end in itertools.pairwise(shapely.get_coordinates(part)):
            length = float(np.hypot(*(end - start)))
            if length < mm_per_px:
                continue
            ux, uy = (end - start) / length
            along = np.arange(0, length, mm_per_px)[:, None]
            cols = np.rint((start[0] + along * ux - offsets * uy) / mm_per_px).astype(int)
            rows = np.rint((start[1] + along * uy + offsets * ux) / mm_per_px).astype(int)
            at = np.clip(rows, 0, walls.shape[0] - 1), np.clip(cols, 0, walls.shape[1] - 1)
            total += length * float((~walls[at].any(axis=1)).mean())
    return total


def _carved(rooms: Sequence[shapely.Polygon], shape: shapely.Polygon, plan: _Plan) -> list[shapely.Polygon]:
    """`rooms` khi `shape` thành một phòng: phòng bị nó lấn chỉ còn phần ngoài, phần nhỏ hơn `MIN_ROOM_AREA_M2` hay
    không tên mà hở nhiều (`_BACKED`: khoảng ngoài nhà bị khép nhầm vào phòng) thì bỏ."""
    whole = [room for room in rooms if room.intersection(shape).area < 1]
    rest = [part for room in rooms for part in _outside(room, shape, plan) if part.area / 1e6 >= MIN_ROOM_AREA_M2]
    around = shapely.union_all([room.buffer(_RING_MM) for room in (*whole, shape)])
    named = [seed.centre for seed in plan.marks.seeds]
    kept = []
    for part in rest:
        bare = part.exterior.difference(plan.solid(part)).difference(around).length
        if any(part.contains(centre) for centre in named) or bare <= (1 - _BACKED) * part.exterior.length:
            kept.append(part)
    return [*whole, *kept, shape]


def _outside(room: shapely.Polygon, shape: shapely.Polygon, plan: _Plan) -> list[shapely.Polygon]:
    """Các đa giác của phần `room` ngoài `shape`; phòng không bị lấn → rỗng.

    Mảnh thừa mà tường có sẵn nay chia hẳn (trước đó thông nhau vòng qua `shape`) thành từng phòng, trừ khi có vụn.
    """
    if room.intersection(shape).area < 1:
        return []
    found: list[shapely.Polygon] = []
    for part in shapely.get_parts(room.difference(shape)):
        walls = [line for line in plan.centrelines if line.intersects(part.buffer(-2 * _RING_MM))]
        cells = shapely.get_parts(
            shapely.polygonize(list(shapely.get_parts(shapely.union_all([part.boundary, *walls]))))
        )
        inside = [cell for cell in cells if part.contains(cell.representative_point())]
        found += inside if all(cell.area / 1e6 >= MIN_ROOM_AREA_M2 for cell in inside) else [part]
    return found


def split_on_axes(
    rooms: Sequence[shapely.Polygon], walls: Sequence[Wall], marks: PlanMarks, mm_per_px: float
) -> list[shapely.Polygon]:
    """Phòng còn chứa ≥ 2 nhãn cắt theo đường trục nằm giữa các nhãn (`_axis_cut`), lặp tới khi hết chỗ cắt.

    Dành cho nhãn bản vẽ không ghi diện tích hay OCR sót số: vách hai bên dừng ở trục, phần giữa để thông. Phòng không
    đổi giữ nguyên đối tượng cũ.
    """
    if not walls or not marks.axes:
        return list(rooms)
    plan = _plan(walls, marks, None, mm_per_px)
    tips = shapely.MultiPoint([(p.x, p.y) for w in walls for p in (w.centreline.start, w.centreline.end)])
    done: list[shapely.Polygon] = []
    waiting = list(reversed(rooms))
    while waiting:
        room = waiting.pop()
        inside = [seed for seed in marks.seeds if room.contains(seed.centre)]
        parts = _axis_cut(room, inside, plan, tips) if len(inside) > 1 else None
        if parts is None:
            done.append(room)
        else:
            waiting += parts
    return done


def _axis_cut(
    room: shapely.Polygon, inside: Sequence[RoomSeed], plan: _Plan, tips: shapely.MultiPoint
) -> list[shapely.Polygon] | None:
    """Hai mảnh của `room` theo đường trục hợp lệ tốt nhất, hoặc `None`.

    Đoạn trục hợp lệ: chia đúng hai mảnh mà mảnh nào cũng có nhãn và đủ số ghi của các nhãn trong nó (`_AXIS_SHORT`),
    không đi qua chữ, có đầu tường ở ít nhất một đầu (`_TIP_MM`). Chọn đoạn không cắt ngang vế thang (hộp `stair` kéo
    dài gấp ba theo chiều dài: tầng trệt chỉ vẽ nửa vế dưới nét cắt), rồi đoạn hở ngắn nhất.
    """
    solid = plan.solid(room)
    flights = [_flight(edges) for edges in itertools.batched(plan.marks.borders, 4)]
    best: tuple[tuple[bool, float], list[shapely.Polygon]] | None = None
    for axis in plan.marks.axes:
        for chord in shapely.get_parts(_extended(axis).intersection(room)):
            if chord.length <= _RING_MM or any(chord.intersects(seed.text) for seed in inside):
                continue
            if min(tips.distance(shapely.Point(end)) for end in (chord.coords[0], chord.coords[-1])) > _TIP_MM:
                continue
            parts = [part for part in split(room, _extended(chord)).geoms if isinstance(part, shapely.Polygon)]
            if len(parts) != 2 or not all(_holds(part, inside, solid) for part in parts):
                continue
            cost = any(chord.crosses(flight) for flight in flights), float(chord.difference(solid).length)
            if best is None or cost < best[0]:
                best = cost, parts
    return None if best is None else best[1]


def _holds(part: shapely.Polygon, seeds: Sequence[RoomSeed], solid: BaseGeometry) -> bool:
    """`part` đủ lớn, có nhãn và không hụt tổng số ghi của các nhãn trong nó quá `_AXIS_SHORT`."""
    held = [seed.m2 or 0.0 for seed in seeds if part.contains(seed.centre)]
    if not held or part.area / 1e6 < MIN_ROOM_AREA_M2:
        return False
    return _clear_m2(part, solid) >= (1 - _AXIS_SHORT) * sum(held)


def _flight(edges: Sequence[shapely.LineString]) -> shapely.Polygon:
    """Hộp bao các mép thang `edges` kéo dài thêm một lần chiều dài ở mỗi đầu theo cạnh dài."""
    x0, y0, x1, y1 = shapely.union_all(edges).bounds
    dx, dy = (x1 - x0, 0.0) if x1 - x0 > y1 - y0 else (0.0, y1 - y0)
    return shapely.box(x0 - dx, y0 - dy, x1 + dx, y1 + dy)
