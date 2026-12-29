"""Lan can, tường rào, vách kính ngoài sân thành tường thấp; tường bao chỉ còn ôm phần nhà thật (RAO-01).

Mô hình nhận cả lan can sân thượng, ban công và tường rào là tường. Bước dựng cho mọi tường cùng chiều cao tầng, luật
hậu xử lý gán `envelope` cho đường ngoài cùng, nên sân thượng thành phòng kín cao hết tầng. Ở đây, sau khi phòng đã có
tên và khúc thẳng hàng đã gộp, mỗi tường được dò hai bên theo từng `_STEP_MM`:

- một bên là phòng trong nhà → tường nhà (đoạn nằm giữa nhà và trời là `envelope`);
- cả hai bên ngoài trời → tường thấp, nếu chỗ đó đúng là ngoài trời: sân thượng, sân phơi, vườn trên mái thì chỉ cần
  chữ; lô gia, ban công, sân không tên thì má bên của lô gia cũng "hai bên ngoài trời" mà vẫn cao hết tầng, nên phải
  thêm nét vẽ khác tường nhà (`_Style`);
- trong nhà chỉ có một chỗ là lan can: tường mảnh, không ô mở, giữa ô thông tầng và lối đi hay phòng sinh hoạt; quanh
  thang và giếng trời cũng vậy nhưng vách xây cao nhiều hơn, nên phải thêm nét bút mảnh.

Nét bút (KHUNG-01): bản vẽ in nét bao tường bị cắt đậm hơn nét bao lan can (đo 46 căn: lan can 0,60-0,68 nét tường nhà,
tường nhà từ 0,9). Trang nào có cả hai cỡ nét thì tường nét đậm không bị hạ, trừ khi chữ trên bản vẽ ghi chiều cao.

Bản vẽ không cốt sàn, không sân thượng là căn hộ (`_is_house`): không có sân, sân phơi là lô gia, và tường thấp phải
vừa mảnh vừa khác nét tường nhà, trừ cạnh ngoài của ban công có tên chỉ vẽ hai nét rỗng (`_Site.balustrade`). Không
chắc thì giữ cao: tường nhà bị hạ nhầm nặng hơn lan can bị sót.

Tường nửa nhà nửa rào được cắt ở chỗ hết nhà. Tường thấp mang `kind="partition"` vì hợp đồng không có loại riêng;
`heightMm` khác `DEFAULT_WALL_HEIGHT_MM` nên bước ghi (`with_floor_height`) không nâng nó lên chiều cao tầng.
"""

import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Final, Literal

import numpy as np
import shapely

from apps.worker.pipeline_build.geometry import Scaling
from apps.worker.pipeline_build.ids import new_spatial_id
from apps.worker.pipeline_build.residual import PageRaster
from packages.core.clock import Clock
from packages.domain.rules_ai.constants import EXTERIOR_PROBE_MM
from packages.domain.spatial import Opening, Point, Room, Segment, SpatialLayer, Wall, js_round
from packages.domain.spatial.model import WallPaint
from packages.ml_contracts.artifacts import TextPx
from packages.vision.dimensions.rooms import ROOM_USAGE_NAMES, room_label_key

__all__ = ["is_ground", "names_balcony", "settle_low_walls"]

type _Zone = Literal["indoor", "sky", "porch", "vague", "unnamed", "none"]
"""Vùng một bên tường: trong nhà; lộ trời (chữ ghi sân thượng, sân phơi…); lô gia, ban công, hiên có tên; lô gia máy
đoán, hay vùng không tên ở nhà có tầng; phòng không tên ở căn hộ (gần như luôn trong nhà); không phòng nào."""

RAILING_MM: Final = 1100
"""Cao lan can khi bản vẽ không ghi (QCVN 05: tối thiểu 1100 từ tầng 2)."""
FENCE_MM: Final = 1800
"""Cao tường rào ở tầng có cốt ±0.000 khi bản vẽ không ghi."""
_NOTE_HEIGHT_MM: Final = (300, 2500)
"""Khoảng chiều cao tường thấp tin được trong chữ ghi chú; ngoài khoảng là đọc sai ("h = 100")."""
_NOTE_REACH_MM: Final = 3000
"""Ghi chú chiều cao nằm ngoài phòng áp cho tường thấp cách nó không quá chừng này."""
_STEP_MM: Final = 150
_SLICES: Final = 5
_MIN_RUN_MM: Final = 600
"""Đoạn ngắn hơn không tách riêng: quanh nút tường điểm dò rơi vào thân tường kề, không thuộc phòng nào."""
_SNAP_MM: Final = 500
"""Chỗ cắt dời về tim tường ngang gần nhất trong tầm này: nhà hết ở góc tường, không ở mép phòng."""
_THIN: Final = 0.75
"""Bề dày đo ≤ 0,75 tường nhà (tường 220, lan can 60-150)."""
_RAIL_MM: Final = 150
"""Lan can xây dày nhất; vách thật cạnh ô thông tầng của nhà ống dày hơn (anh13: 178)."""
_GLASS_MM: Final = 80
"""Mỏng hơn mọi tường xây (gạch 100): vách kính, lan can."""
_HOLLOW: Final = 0.6
"""Mực trong thân ≤ 0,6 mực tường nhà: tường nhà gạch chéo hay tô đặc, lan can hai nét rỗng."""
_RAIL_LINES: Final = (1, 2)
"""Lan can cắt ngang là hai nét (một, khi tường máy đặt lệch chỉ chạm một mép); cửa sổ có thêm nét kính: từ ba nét."""
_RAIL_DARK: Final = 0.3
"""Mực trên lát cắt ngang nhiều hơn mức này là mép một tường tô đặc, không phải hai nét lan can."""
_SOLID: Final = 2.5
"""Mực ≥ 2,5 lần tường nhà: lan can tô đen trong bản tường gạch chéo."""
_FILLED: Final = 0.2
"""Tường nhà ít mực hơn mức này là bản vẽ tường hai nét rỗng: mực không phân được lan can với tường nhà."""
_DARK_GRAY: Final = 128
_SIGHT_MM: Final = 20_000.0
"""Tầm nhìn ra ngoài: dài hơn mọi căn hộ."""
_WAY_OUT_MM: Final = 1250
"""Nửa bề rộng lối thông ra ngoài: khe rộng hơn 2,5 m thì chỗ đó là sân, hẹp hơn thì có thể là phòng chưa khép."""
_SHUT_SHARE: Final = 0.2
"""Khúc có quá một phần năm nhìn vào chỗ trống bị vây là tường nhà; phần sát góc không bao giờ thấy lòng chỗ trống."""
_OPEN_SHARE: Final = 0.25
"""Phòng có quá một phần tư chu vi không tường, không giáp phòng khác là khoảng sân máy tự khép."""

_CROSSING_SIN: Final = math.sin(math.radians(30))
"""Hai tường lệch hướng ít nhất 30° mới tạo góc nhà."""

_SKY: Final = re.compile(
    r"\bsan\W*(thu\S{0,3}ng\b|vuon|sau\b|truoc|pergola|choi\b|tr\S{0,2}i\b)"
    r"|\bvu\S{1,2}n tr\S{1,2}n mai|^pergola\b"
)
_DRYING: Final = re.compile(r"\bsan\W*ph[o0]\W?[i1l!]?(?!\w)")
"""Sân phơi: lộ trời ở nhà có tầng, nhưng ở căn hộ là lô gia xây kín (`_is_house`)."""
_BALCONY: Final = re.compile(r"\bban c[o0]ng\b|\bl[o0] ?gia\b")
_PORCH: Final = re.compile(r"\bban c[o0]ng|\bl[o0] ?gia|\bhien\b|^rao\b")
"""Chữ mở đầu bằng "rào" ghi trong dải hẹp giữa nhà và rào: dải ấy là sân dù máy khép thành phòng (anh14)."""
_INDOOR: Final = re.compile(r"\bgiat\W*ph[o0]|\bgara|\bnha xe")
"""Giặt phơi, nhà xe là phòng trong nhà dù máy đặt công năng lô gia."""
_SHAFT: Final = re.compile(r"\bky thuat\b")
_COVERED: Final = re.compile(r"\bmai che")
_ROOFLIGHT: Final = re.compile(r"\bma[i1l] kinh")
"""Gờ hộp mái kính trên sân thượng: khoảng nằm trong gờ không phải phòng, dù máy khép thành phòng và đặt tên."""
_PEN_THIN: Final = (0.5, 0.8)
"""Nét bao so với nét bao tường nhà: trong khoảng này là lan can; mảnh hơn nữa là đo trúng nét khác."""
_PEN_HEAVY: Final = 0.85
_PEN_REACH_MM: Final = 80.0
"""Nét bao nằm quanh mép tường trong tầm này (tim đo lệch, bề dày làm tròn)."""
_PEN_OUTLINE: Final = 0.65
"""Nét bao dày quá chừng này bề dày tường là tường tô đặc, hay tờ thu nhỏ hai nét dính nhau: không so được cỡ bút."""
_PEN_FILLED: Final = 0.7
"""Tường tô đặc không có nét bao: đo từ tim ra mép chỉ thấy nửa bề dày thân tường."""
_VOID: Final = re.compile(r"^(?:[o0] |khoang )?th[o0]ng t[a4]ng")
"""Tên của chính ô thông tầng; "sảnh thông tầng" là phòng có khoảng thông bên trên."""
_LIGHT_WELL: Final = re.compile(r"\bgi[e3]ng tr[o0]i")
_GALLERY: Final = frozenset({"corridor", "livingRoom", "stairwell"})
"""Công năng nhìn xuống ô thông tầng qua lan can; phòng ngủ, WC cạnh ô đó có vách ngăn cao hết tầng."""
_RAILING: Final = re.compile(r"\blan can|\bvach kinh|\brao\b|\btuong")
_GLASS: Final = re.compile(r"\b(vach|lan can) kinh\b")
_GLASS_PAINT: Final = WallPaint(interior="library:preset-glass", exterior="library:preset-glass")
"""Hai mặt cùng vật liệu này thì AppFront vẽ tường thành vách kính (`domain/walls/glass.ts`)."""
_HEIGHT: Final = re.compile(r"(?:\bh\s*=|\bcao)\s*(\d+(?:[.,]\d+)?)\s*(m\b|mm\b)?")
_ELEVATION: Final = re.compile(r"\+\s?(?:[2-9]|1\d)[.,]\d{3}\b")
"""Cốt sàn từ 2 tới dưới 20 m: tầng trên của nhà thấp tầng; bản vẽ căn hộ không ghi, tháp thì cao hơn."""
_TERRACE: Final = re.compile(r"\bsan\W*thu\S{0,3}ng\b|\bpergola\b|\btum\b|\bvu\S{1,2}n tr\S{1,2}n mai")
_GROUND: Final = re.compile(r"(?<![\d.,])0[.,]000\b")


@dataclass(frozen=True, slots=True)
class _Note:
    """Chữ ghi chiều cao lan can, tường rào, vách kính: chỗ đặt chữ, chiều cao (mm), có ghi là kính không."""

    at: shapely.Point
    height_mm: int
    glass: bool = False


@dataclass(frozen=True, slots=True)
class _Style:
    """Nét vẽ của tường nhà trên bản này: bề dày đo (mm) và tỉ lệ mực trong thân (`None`: không trang, tường rỗng)."""

    thickness_mm: float
    ink: float | None
    house: bool
    """Nhà có tầng hay sân thượng, không phải căn hộ (`_is_house`)."""
    ground: bool
    """Tầng có cốt ±0.000: tường rào có thể có cổng."""
    pen_px: float | None
    """Bề dày nét bao; `None`: không trang hay tường tô đặc."""
    mm_per_px: float
    outdoors: bool
    """Có sân: tầng trệt, hay có chữ ngoài trời. Không thì tường không giáp phòng nào là phòng máy bỏ sót."""


@dataclass(frozen=True, slots=True)
class _Probe:
    """Các điểm dò dọc một tường: khoảng cách từ đầu tim, phòng mỗi bên (-1: không phòng), mực trong thân, bề dày nét
    bao (px, 0: không thấy nét), số nét cắt ngang, có bị vây, nhìn thẳng ra mỗi bên có gặp tường khác."""

    along: np.ndarray
    sides: np.ndarray
    ink: np.ndarray
    pen: np.ndarray
    lines: np.ndarray
    enclosed: np.ndarray
    blocked: np.ndarray


def _length(wall: Wall) -> float:
    """Chiều dài tim (dây của tường cong), mm."""
    line = wall.centreline
    return math.dist((line.start.x, line.start.y), (line.end.x, line.end.y))


def _measured(wall: Wall) -> float:
    """Bề dày đo, chưa có thì bề dày đang đặt."""
    return float(wall.detected_thickness_mm or wall.thickness_mm)


def _line(wall: Wall) -> shapely.LineString:
    """Tim tường (dây của tường cong)."""
    line = wall.centreline
    return shapely.LineString([(line.start.x, line.start.y), (line.end.x, line.end.y)])


class _Plan:
    """Mặt bằng để dò: phòng (điểm thuộc phòng nhỏ nhất chứa nó), trang, và các ô bị tường vây kín."""

    def __init__(self, layer: SpatialLayer, page: PageRaster | None, mm_per_px: float) -> None:
        """Dựng chỉ mục phòng và vùng bị vây một lần cho cả lớp."""
        self.rooms = [shapely.Polygon([(p.x, p.y) for p in room.outline]) for room in layer.rooms]
        self.order = np.argsort(np.argsort([-polygon.area for polygon in self.rooms]))
        self.tree = shapely.STRtree(self.rooms)
        self.page, self.mm_per_px = page, mm_per_px
        self.walls = layer.walls
        self.lines = shapely.STRtree([_line(wall) for wall in layer.walls])
        self.bodies = shapely.union_all(
            [_line(wall).buffer(wall.thickness_mm / 2 + _WAY_OUT_MM, quad_segs=2) for wall in layer.walls]
        )
        holes = [shapely.Polygon(ring) for part in shapely.get_parts(self.bodies) for ring in part.interiors]
        self.holes = shapely.union_all(holes)
        shapely.prepare(self.holes)

    def rooms_at(self, points: np.ndarray) -> np.ndarray:
        """Chỉ số phòng nhỏ nhất chứa từng điểm (n x 2), -1 khi không phòng nào."""
        found = np.full(len(points), -1)
        at, room = self.tree.query(shapely.points(points), predicate="intersects")
        order = np.argsort(self.order[room], kind="stable")
        found[at[order]] = room[order]
        return found

    def probe(self, wall: Wall) -> _Probe:
        """Dò hai bên và mực trong thân của một tường; tường cong dò theo cung (xấp xỉ parabol)."""
        line, length = wall.centreline, _length(wall)
        count = max(3, math.ceil(length / _STEP_MM))
        share = (np.arange(count) + 0.5) / count
        run = np.array([line.end.x - line.start.x, line.end.y - line.start.y])
        normal = np.array([-run[1], run[0]]) / length
        bulge = -4 * wall.curve_offset_mm * share * (1 - share)
        centre = np.array([line.start.x, line.start.y]) + np.outer(share, run) + np.outer(bulge, normal)
        reach = normal * (wall.thickness_mm / 2 + EXTERIOR_PROBE_MM)
        far = normal * (wall.thickness_mm / 2 + _WAY_OUT_MM + EXTERIOR_PROBE_MM)
        return _Probe(
            along=share * length,
            sides=np.stack([self.rooms_at(centre + reach), self.rooms_at(centre - reach)], axis=1),
            ink=self._ink(centre, normal * wall.thickness_mm * 0.35),
            pen=self._pen(centre, normal, wall.thickness_mm / 2),
            lines=self._lines(centre, normal, wall.thickness_mm / 2),
            enclosed=np.stack([shapely.contains_xy(self.holes, centre + s * far) for s in (1, -1)], axis=1),
            blocked=np.stack([self._blocked(centre + s * reach, s * normal) for s in (1, -1)], axis=1),
        )

    def _blocked(self, start: np.ndarray, way: np.ndarray) -> np.ndarray:
        """Đi thẳng từ từng điểm theo `way` có gặp tường nào không: chưa ra khỏi nhà."""
        rays = shapely.linestrings(np.stack([start, start + way * _SIGHT_MM], axis=1))
        hit = np.zeros(len(start), dtype=np.bool_)
        hit[np.unique(self.lines.query(rays, predicate="intersects")[0])] = True
        return hit

    def _ink(self, centre: np.ndarray, half: np.ndarray) -> np.ndarray:
        """Tỉ lệ điểm mực trong 70 % giữa bề dày tại từng điểm dò; không có trang → mảng rỗng."""
        if self.page is None:
            return np.zeros(0)
        return np.asarray(self._dark(self.page, centre, np.linspace(-1, 1, 9)[:, None] * half).mean(axis=(1, 2)))

    def _pen(self, centre: np.ndarray, normal: np.ndarray, half_mm: float) -> np.ndarray:
        """Bề dày nét bao (px) tại từng điểm dò: khúc mực dài nhất cắt ngang từ tim ra quá mép tường, lấy mặt đậm."""
        if self.page is None:
            return np.zeros(0)
        across = np.arange(0, half_mm + _PEN_REACH_MM, self.mm_per_px / 2)[:, None] * normal
        best = np.zeros((len(centre), _SLICES))
        for side in (1, -1):
            run = np.zeros_like(best)
            for dark in np.moveaxis(self._dark(self.page, centre, side * across), 2, 0):
                run = (run + 0.5) * dark
                best = np.maximum(best, run)
        return np.asarray(np.median(best, axis=1))

    def _lines(self, centre: np.ndarray, normal: np.ndarray, half_mm: float) -> np.ndarray:
        """Số nét rời nhau trên lát cắt ngang tại từng điểm dò (tường tô đặc: 0); không có trang → mảng rỗng."""
        if self.page is None:
            return np.zeros(0)
        reach = half_mm + _PEN_REACH_MM
        dark = self._dark(self.page, centre, np.arange(-reach, reach, self.mm_per_px / 2)[:, None] * normal)
        starts = dark[..., 1:] & ~dark[..., :-1]
        lines = np.where(dark.mean(axis=2) > _RAIL_DARK, 0, starts.sum(axis=2) + dark[..., 0])
        return np.asarray(np.median(lines, axis=1))

    def _dark(self, page: PageRaster, centre: np.ndarray, offsets: np.ndarray) -> np.ndarray:
        """Điểm mực đậm ở `offsets` (mm) quanh từng điểm dò: mảng (điểm dò, lát, độ lệch)."""
        # Gạch chéo cách nhau 100-200 mm: lấy năm lát trong mỗi bước dò để không trượt giữa hai nét.
        step = np.gradient(centre, axis=0)
        slices = centre[:, None, :] + np.linspace(-0.4, 0.4, _SLICES)[None, :, None] * step[:, None, :]
        points = (slices[:, :, None, :] + offsets) / self.mm_per_px
        cols = np.clip(np.rint(points[..., 0]).astype(int), 0, page.gray.shape[1] - 1)
        rows = np.clip(np.rint(points[..., 1]).astype(int), 0, page.gray.shape[0] - 1)
        return np.asarray(page.gray[rows, cols] < _DARK_GRAY)


def _notes(texts: Sequence[TextPx], centres: Sequence[shapely.Point]) -> list[_Note]:
    """Chữ ghi chiều cao tường thấp ("VÁCH KÍNH H=1200", "TƯỜNG LAN CAN H = 1,1 m"); số ngoài `_NOTE_HEIGHT_MM` bỏ."""
    notes = []
    for text, centre in zip(texts, centres, strict=True):
        found = _HEIGHT.search(text.text.casefold())
        label = room_label_key(text.text)
        if found is None or not _RAILING.search(label):
            continue
        value = float(found[1].replace(",", "."))
        height = js_round(value * 1000 if found[2] == "m" or value < 10 else value)
        if _NOTE_HEIGHT_MM[0] <= height <= _NOTE_HEIGHT_MM[1]:
            notes.append(_Note(centre, height, glass=_GLASS.search(label) is not None))
    return notes


def _open_shares(plan: _Plan, layer: SpatialLayer) -> list[float]:
    """Phần chu vi mỗi phòng không có tường và không giáp phòng khác."""
    walls = np.array([_line(w).buffer(w.thickness_mm / 2 + EXTERIOR_PROBE_MM) for w in layer.walls])
    tree = shapely.STRtree(walls)
    shares = []
    for index, polygon in enumerate(plan.rooms):
        near = [plan.rooms[k] for k in plan.tree.query(polygon, predicate="dwithin", distance=300) if k != index]
        built = shapely.union_all(walls[tree.query(polygon.exterior)])
        bare = polygon.exterior.difference(built).difference(shapely.union_all(near).buffer(300))
        shares.append(bare.length / polygon.exterior.length)
    return shares


def _zone_of(room: Room, words: Sequence[str], open_share: float, *, house: bool) -> _Zone:
    """Vùng của một phòng từ chữ nằm trong nó (`room_label_key`), tên và công năng máy đặt.

    Lối đi hở quá `_OPEN_SHARE` chu vi (trước nhà) là sân có mái hay không, xét như hiên; phòng khác hở là máy khép sót.
    """
    said = (*words, room_label_key(room.name))
    if any(_INDOOR.search(word) for word in said):
        return "indoor"
    drying = any(_DRYING.search(word) for word in said)
    if drying or any(_SKY.search(word) for word in said):
        covered = any(_COVERED.search(word) for word in said) or (drying and not house)
        return "porch" if covered else "sky"
    if any(_PORCH.search(word) for word in words):
        return "porch"
    if any(_ROOFLIGHT.search(word) for word in words):
        return "vague"
    # Hộp kỹ thuật máy tự đặt tên cho khoang hẹp không chữ: có thể là bồn cây trước cửa sổ.
    shaft = _SHAFT.search(room_label_key(room.name)) and not any(_SHAFT.search(word) for word in words)
    if room.usage == "loggia" or (shaft and house):
        return "vague"
    if room.name.startswith(ROOM_USAGE_NAMES["other"]):
        return "vague" if house else "unnamed"
    return "porch" if room.usage == "corridor" and open_share > _OPEN_SHARE else "indoor"


@dataclass(frozen=True, slots=True)
class _Voids:
    """Phòng (chỉ số) mà cạnh nó có thể là lan can trong nhà."""

    open: Collection[int]
    """Ô thông tầng."""
    galleries: Collection[int]
    """Phòng nhìn xuống ô thông tầng (`_GALLERY`)."""
    shafts: Collection[int]
    """Giếng trời, buồng thang, phòng có thang hay có chữ thông tầng (máy hay khép thang, ô thông chung với lối đi)."""
    around: Collection[int]
    """Lối đi, phòng sinh hoạt quanh `shafts`."""


@dataclass(slots=True)
class _Site:
    """Một tường kèm số dò của nó; `low[i]` = điểm dò `i` thuộc tường thấp."""

    wall: Wall
    probe: _Probe
    spans: Sequence[tuple[float, float, str]]
    """Khoảng `[đầu, cuối)` trên tim và loại của từng ô mở."""
    low: np.ndarray

    def rail(self, voids: _Voids, style: _Style) -> np.ndarray:
        """Điểm dò thuộc lan can trong nhà: khúc tường mảnh không ô mở, một bên là ô thông, bên kia là lối đi.

        Ô thông không phải ô thông tầng (`voids.shafts`) thì khúc ấy phải vẽ bằng nét bút lan can.
        """
        along, sides = self.probe.along, self.probe.sides
        low = np.zeros(len(along), dtype=np.bool_)
        if _measured(self.wall) > min(_RAIL_MM, _THIN * style.thickness_mm):
            return low
        for rooms, others, proof in ((voids.open, voids.galleries, False), (voids.shafts, voids.around, True)):
            found = (np.isin(sides, list(rooms)) & np.isin(sides, list(others))[:, ::-1]).any(axis=1)
            for start, end in np.flatnonzero(np.diff(found, prepend=False, append=False)).reshape(-1, 2).tolist():
                picked = slice(start, end)
                door = any(near < along[end - 1] and far > along[start] for near, far, _ in self.spans)
                glass = _measured(self.wall) <= _GLASS_MM  # mảnh hơn mọi vách xây: hai nét dính nhau, không đo được bút
                drawn = glass or self.thin_pen(picked, style) if proof else (self.pen(picked, style) or 0) < _PEN_HEAVY
                if not door and drawn:
                    low[picked] = True
        return low

    def pen(self, picked: slice, style: _Style) -> float | None:
        """Nét bao của khúc `picked` so với nét bao tường nhà, đo ngoài các ô mở; không đo được → `None`."""
        widths = self.probe.pen[picked][self.free()[picked]] if style.pen_px else self.probe.pen[:0]
        if not widths.size or not style.pen_px:
            return None
        width = float(np.median(widths))
        return width / style.pen_px if width * style.mm_per_px <= _PEN_OUTLINE * _measured(self.wall) else None

    def thin_pen(self, picked: slice, style: _Style) -> bool:
        """Khúc `picked` vẽ bằng nét bút lan can (`_PEN_THIN`), ruột không tô đặc."""
        share = self.pen(picked, style)
        if share is None or self.probe.ink[picked][self.free()[picked]].mean() >= _PEN_FILLED:
            return False
        return _PEN_THIN[0] <= share <= _PEN_THIN[1]

    def balustrade(self, zones: Sequence[_Zone], style: _Style) -> np.ndarray:
        """Điểm dò thuộc lan can ban công căn hộ: giữa ban công có tên và ngoài trời, vẽ hai nét ruột rỗng.

        Mô hình hay đọc hai nét ấy thành cửa sổ, cửa lùa. Cửa lùa thật cũng hai nét, nhưng sau nó còn tường nhà (phòng
        chưa khép được). Tường nhà vẽ rỗng thì không phân được.
        """
        if style.house or style.ink is None or not self.probe.lines.size:
            return np.zeros(len(self.probe.along), dtype=np.bool_)
        rim = np.array([pair == {"porch", "none"} for pair in self.pairs(zones)])
        shut = (self.probe.enclosed & (self.probe.sides < 0)).any(axis=1)
        doors = np.zeros(len(rim), dtype=np.bool_)
        for start, end, kind in self.spans:
            doors |= (kind == "door") & (self.probe.along >= start) & (self.probe.along < end)
        inside = doors & (self.probe.blocked & (self.probe.sides < 0)).any(axis=1)
        return np.asarray(rim & ~shut & ~inside & np.isin(self.probe.lines, _RAIL_LINES))

    def free(self) -> np.ndarray:
        """Điểm dò không nằm trong ô mở nào."""
        clear = np.ones(len(self.probe.along), dtype=np.bool_)
        for start, end, _ in self.spans:
            clear &= (self.probe.along < start) | (self.probe.along >= end)
        return clear

    def pairs(self, zones: Sequence[_Zone]) -> list[frozenset[_Zone]]:
        """Cặp vùng hai bên của từng điểm dò; `zones[-1]` là `none`."""
        return [frozenset((zones[a], zones[b])) for a, b in self.probe.sides.tolist()]

    def facade(self, zones: Sequence[_Zone]) -> np.ndarray:
        """Điểm dò nằm giữa phòng trong nhà và ngoài trời (chỗ trống bị tường vây là phòng chưa khép, không tính)."""
        shut = (self.probe.enclosed & (self.probe.sides < 0)).any(axis=1)
        outer = [len(pair) == 2 and "indoor" in pair and not pair & {"vague", "unnamed"} for pair in self.pairs(zones)]
        found: np.ndarray = np.array(outer, dtype=np.bool_) & ~shut
        return found


def _house_style(
    sites: Sequence[_Site],
    zones: Sequence[_Zone],
    texts: Sequence[TextPx],
    notes: Sequence[_Note],
    mm_per_px: float,
    *,
    ground: bool,
) -> _Style | None:
    """Trung vị bề dày, mực và nét bao của tường mặt ngoài nhà; không có mặt ngoài nào → `None` (không có gì để so)."""
    thickness: list[float] = []
    inks: list[np.ndarray] = []
    pens: list[np.ndarray] = []
    for site in sites:
        outer = site.facade(zones) & site.free()
        thickness += [_measured(site.wall)] * int(outer.sum())
        inks.append(site.probe.ink[outer] if site.probe.ink.size else site.probe.ink)
        pens.append(site.probe.pen[outer] if site.probe.pen.size else site.probe.pen)
    if not thickness:
        return None
    ink, pen = np.concatenate(inks), np.concatenate(pens)
    pen_px, wall_mm = float(np.median(pen)) if pen.size else 0.0, float(np.median(thickness))
    words = [room_label_key(text.text) for text in texts]
    return _Style(
        thickness_mm=wall_mm,
        ink=float(ink.mean()) if ink.size and ink.mean() >= _FILLED else None,
        pen_px=pen_px if 0 < pen_px * mm_per_px <= _PEN_OUTLINE * wall_mm else None,
        mm_per_px=mm_per_px,
        house=ground or _is_house(texts),
        ground=ground,
        outdoors=ground
        or bool(notes)
        or any(pattern.search(word) for word in words for pattern in (_SKY, _DRYING, _PORCH, _INDOOR)),
    )


def _is_house(texts: Sequence[TextPx]) -> bool:
    """Bản vẽ có dấu của nhà thấp tầng (cốt sàn) hay có sân thượng, vườn trên mái, pergola, tum."""
    return is_ground(texts) or any(
        _ELEVATION.search(text.text) or _TERRACE.search(room_label_key(text.text)) for text in texts
    )


def is_ground(texts: Sequence[TextPx]) -> bool:
    """Bản vẽ là tầng cốt ±0.000: có chữ ấy và không ít hơn cốt tầng trên ("xuống P. khách ±0.000" ghi ở tầng 2)."""
    zero, above = (sum(bool(sign.search(text.text)) for text in texts) for sign in (_GROUND, _ELEVATION))
    return 0 < zero >= above


def names_balcony(texts: Sequence[TextPx]) -> bool:
    """Bản vẽ ghi ban công hay lô gia: sàn ở trên cao dù dự án đặt nó làm tầng thấp nhất (căn hộ ở "Tầng trệt")."""
    return any(_BALCONY.search(room_label_key(text.text)) for text in texts)


def _is_low(site: _Site, picked: slice, zones: frozenset[_Zone], style: _Style, *, noted: bool) -> bool:
    """Khúc `picked` (cùng cặp phòng hai bên) có phải tường thấp không; luật ở docstring module."""
    if zones & {"indoor", "unnamed"}:
        return False
    shut = (site.probe.enclosed & (site.probe.sides < 0))[picked]
    if shut.any(axis=1).mean() > _SHUT_SHARE:
        return False
    along = site.probe.along[picked]
    kinds = {kind for start, end, kind in site.spans if start < along[-1] and end > along[0]}
    ink, clear = site.probe.ink[picked] if site.probe.ink.size else site.probe.ink, site.free()[picked]
    fill = float(ink[clear].mean()) if ink.size and clear.any() else None
    # Cửa sổ là chứng cứ tường nhà: phải gần như rỗng hẳn mới coi hộp cửa sổ là đọc nhầm nét lan can.
    hollow = _HOLLOW / 2 if "window" in kinds else _HOLLOW
    drawn = fill is not None and style.ink is not None and not hollow * style.ink < fill < _SOLID * style.ink
    thin = _measured(site.wall) <= _THIN * style.thickness_mm
    pen = (thin or "window" not in kinds) and site.thin_pen(picked, style)
    unlike = drawn or _measured(site.wall) <= _GLASS_MM or pen
    if "sky" in zones:
        return unlike or thin or not kinds
    # Căn hộ không có sân, mặt lô gia hay lắp kính cao hết tầng, tường tô nhạt cũng ít mực: lan can phải vừa mảnh vừa
    # khác nét tường nhà.
    railing = thin and (drawn or style.ink is None)
    if not (style.house or noted) and (zones == {"none"} or "window" in kinds or not railing):
        return False
    # Vách giữa hai lô gia thường xây cao hết tầng, trừ khi vẽ bằng nét bút lan can; không có nét ấy thì vùng chưa rõ
    # phải chờ `_promote`.
    if "none" not in zones:
        return pen or (unlike and thin and "vague" not in zones)
    if "door" in kinds and not (noted or style.ground):  # cổng chỉ có ở rào sân; lan can trên cao không có cửa
        return False
    # Khúc ngắn đứng ngoài mọi phòng có thể là mẩu tường: phải có nét bút lan can, hay mảnh hơn mọi vách xây.
    rail = pen or _measured(site.wall) <= _GLASS_MM or _length(site.wall) >= _MIN_RUN_MM
    if zones == {"none"} and not (noted or (style.outdoors and rail)):
        return False
    if "vague" not in zones:
        return noted or unlike or (thin and "window" not in kinds)
    return unlike


def _smooth(low: np.ndarray, step_mm: float) -> np.ndarray:
    """Khúc ngắn hơn `_MIN_RUN_MM` theo khúc kề dài hơn, ngắn nhất trước; tường một khúc giữ nguyên."""
    out = low.copy()
    while True:
        edges = [0, *(np.flatnonzero(np.diff(out)) + 1).tolist(), len(out)]
        sizes = [b - a for a, b in pairwise(edges)]
        if len(sizes) < 2 or min(sizes) * step_mm >= _MIN_RUN_MM:
            return out
        k = sizes.index(min(sizes))
        out[edges[k] : edges[k + 1]] = ~out[edges[k]]


def _mark(
    sites: Sequence[_Site],
    zones: Sequence[_Zone],
    notes: Mapping[int, Sequence[int]],
    style: _Style | None,
    voids: _Voids,
) -> None:
    """Đặt `low` cho mọi tường theo vùng hiện tại; `notes[i]`: các phòng có ghi chú chiều cao nằm gần tường `i` nhất."""
    if style is None:
        return
    two_pens = any(site.thin_pen(slice(None), style) for site in sites)
    for index, site in enumerate(sites):
        pairs, sides = site.pairs(zones), site.probe.sides.tolist()
        start = 0
        for end in range(1, len(pairs) + 1):
            if end < len(pairs) and sides[end] == sides[start]:
                continue
            picked = slice(start, end)
            noted = bool(np.isin(site.probe.sides[picked], notes.get(index, ())).any())
            heavy = two_pens and not noted and (site.pen(picked, style) or 0) >= _PEN_HEAVY
            site.low[picked] = not heavy and _is_low(site, picked, pairs[start], style, noted=noted)
            start = end
        site.low = _smooth(
            site.low | site.rail(voids, style) | site.balustrade(zones, style), _length(site.wall) / len(pairs)
        )


def _note_walls(
    sites: Sequence[_Site], zones: Sequence[_Zone], notes: Sequence[_Note], note_rooms: Sequence[int]
) -> dict[int, list[int]]:
    """Ghi chú trong sân có mái che chỉ nói tới tường gần nó nhất, không phải mọi tường quanh sân: tường → phòng."""
    found: dict[int, list[int]] = {}
    for note, room in zip(notes, note_rooms, strict=True):
        if zones[room] != "porch":
            continue
        outer = [
            index
            for index, site in enumerate(sites)
            if ((site.probe.sides == room).any(axis=1) & np.array(["indoor" not in p for p in site.pairs(zones)])).any()
        ]
        if outer:
            found.setdefault(min(outer, key=lambda k: _line(sites[k].wall).distance(note.at)), []).append(room)
    return found


def _promote(sites: Sequence[_Site], zones: list[_Zone]) -> bool:
    """Vùng không tên mà quá nửa mặt ngoài là tường thấp thì là ban công, sân; có đổi vùng nào không."""
    rim = np.zeros((len(zones), 2), dtype=int)
    """Mỗi vùng: số điểm dò mặt ngoài cao, thấp."""
    for site in sites:
        outer = (site.probe.sides < 0).any(axis=1)
        np.add.at(rim, (site.probe.sides[outer].max(axis=1), site.low[outer].astype(int)), 1)
    found = [room for room, zone in enumerate(zones) if zone == "vague" and rim[room, 1] > rim[room, 0]]
    for room in found:
        zones[room] = "porch"
    return bool(found)


def _joints(wall: Wall, plan: _Plan) -> list[float]:
    """Vị trí trên tim `wall` (mm) mà tim một tường không cùng hướng cắt qua hay chạm tới."""
    own, angle = _line(wall), _angle(wall)
    found = []
    for index in plan.lines.query(own, predicate="dwithin", distance=wall.thickness_mm).tolist():
        other = plan.walls[index]
        if abs(math.sin(_angle(other) - angle)) >= _CROSSING_SIN:
            found.append(own.project(shapely.shortest_line(own, _line(other)).interpolate(0)))
    return found


def _angle(wall: Wall) -> float:
    """Hướng tim (radian)."""
    line = wall.centreline
    return math.atan2(line.end.y - line.start.y, line.end.x - line.start.x)


def _cuts(site: _Site, plan: _Plan) -> list[float]:
    """Vị trí cắt trên tim (mm): chỗ `low` đổi, dời về góc tường gần nhất, tránh lòng ô mở. Tường cong không cắt."""
    changes = np.flatnonzero(np.diff(site.low)).tolist()
    if site.wall.curve_offset_mm or not changes:
        return []
    joints = _joints(site.wall, plan)
    cuts = set()
    for change in changes:
        cut = float(site.probe.along[change] + site.probe.along[change + 1]) / 2
        joint = min(joints, key=lambda at: abs(at - cut), default=cut)
        if abs(joint - cut) <= _SNAP_MM:
            cut = joint
        for start, end, _ in site.spans:
            if start < cut < end:
                cut = start if cut - start < end - cut else end
        if 1 <= cut <= _length(site.wall) - 1:
            cuts.add(cut)
    return sorted(cuts)


@dataclass(frozen=True, slots=True)
class _Heights:
    """Chiều cao tường thấp của bản vẽ: ghi chú đọc được, và tầng này có phải tầng trệt không."""

    notes: Sequence[_Note]
    note_rooms: Sequence[int]
    ground: bool

    def of(self, line: shapely.LineString, rooms: set[int], zones: Sequence[_Zone]) -> _Note:
        """Ghi chú trong phòng kề, rồi ghi chú gần `_NOTE_REACH_MM`; không có thì rào ở sân tầng trệt, chỗ khác và mẩu
        ngắn (đầu lan can hiên cạnh cột) 1100."""
        inside = [note for note, room in zip(self.notes, self.note_rooms, strict=True) if room >= 0 and room in rooms]
        near = inside or [note for note in self.notes if line.distance(note.at) <= _NOTE_REACH_MM]
        if near:
            return min(near, key=lambda note: line.distance(note.at))
        porch = any(zones[room] == "porch" for room in rooms)
        fence = self.ground and not porch and line.length >= _MIN_RUN_MM
        return _Note(line.centroid, FENCE_MM if fence else RAILING_MM)


def _is_stray(site: _Site, plan: _Plan, marks: Sequence[shapely.Point]) -> bool:
    """Nét mảnh đứng một mình ngoài trời (mép hồ bơi, mép bồn cây): không phải tường, cũng không phải lan can.

    `marks`: chỗ đặt ghi chú chiều cao và chữ ban công, hiên; nét nằm gần chúng là lan can vẽ rời hai đầu."""
    if _measured(site.wall) > _GLASS_MM or site.spans or (site.probe.sides >= 0).any():
        return False
    line = _line(site.wall)
    alone = len(plan.lines.query(line, predicate="dwithin", distance=_SNAP_MM)) == 1  # chỉ gặp chính nó
    return alone and all(line.distance(mark) > _NOTE_REACH_MM for mark in marks)


def _hosted(
    opening: Opening, start: float, end: float, wall_id: str, height_mm: int | None, *, ground: bool
) -> Opening | None:
    """Ô mở dời sang khúc `[start, end]`; trên tường thấp cửa đi (cổng) không cao quá tường, cửa sổ bị bỏ (đọc nhầm).

    Cổng chỉ có ở tầng trệt (`ground`): ở tầng trên, "cửa" trên lan can là hai nét lan can bị đọc nhầm."""
    if height_mm is not None and (opening.kind == "window" or not ground):
        return None
    offset = min(max(0, js_round(opening.offset_mm - start)), max(0, js_round(end - start) - opening.width_mm))
    height = opening.height_mm if height_mm is None else min(opening.height_mm, height_mm)
    return opening.model_copy(update={"wall_id": wall_id, "offset_mm": offset, "height_mm": height})


def _pieces(
    site: _Site,
    plan: _Plan,
    openings: Sequence[Opening],
    zones: Sequence[_Zone],
    heights: _Heights,
    clock: Clock,
) -> list[tuple[Wall, list[Opening], set[int]]]:
    """Một tường thành các khúc nhà / thấp kèm ô mở và phòng kề của từng khúc; khúc dài nhất giữ id."""
    wall, line, length = site.wall, _line(site.wall), _length(site.wall)
    bounds = [0.0, *_cuts(site, plan), length]
    spans = list(pairwise(bounds))
    lead = max(spans, key=lambda span: span[1] - span[0])
    facade = site.facade(zones)
    out = []
    for start, end in spans:
        inside = (site.probe.along >= start) & (site.probe.along <= end)
        low = bool(site.low[inside].mean() > 0.5)
        rooms = {room for room in np.unique(site.probe.sides[inside]).tolist() if room >= 0}
        note = heights.of(line, rooms, zones) if low else None
        height = note.height_mm if note else None
        wall_id = wall.id if (start, end) == lead else new_spatial_id("wall", clock)
        held = [
            moved
            for item in openings
            if start <= item.offset_mm + item.width_mm / 2 < end
            and (moved := _hosted(item, start, end, wall_id, height, ground=heights.ground)) is not None
        ]
        update: dict[str, object] = {"id": wall_id, "opening_ids": tuple(item.id for item in held)}
        if len(spans) > 1:
            tips = [line.interpolate(at) for at in (start, end)]
            update["centreline"] = Segment(**dict(zip(("start", "end"), map(_point, tips), strict=True)))
        if note is not None:
            update |= {"height_mm": note.height_mm, "kind": "partition"}
            if note.glass:
                update["paint"] = _GLASS_PAINT
        elif wall.kind == "partition" and facade[inside].mean() > 0.5:
            update["kind"] = "envelope"
        out.append((wall.model_copy(update=update), held, rooms))
    return out


def _point(point: shapely.Point) -> Point:
    """Điểm shapely → `Point` mm nguyên."""
    return Point(x=js_round(point.x), y=js_round(point.y))


def _sites(layer: SpatialLayer, plan: _Plan) -> list[_Site]:
    """Dò mọi tường của lớp; ô mở quy về khoảng trên tim tường chủ."""
    spans: dict[str, list[tuple[float, float, str]]] = {}
    for item in layer.openings:
        spans.setdefault(item.wall_id, []).append((item.offset_mm, item.offset_mm + item.width_mm, item.kind))
    probes = [plan.probe(wall) for wall in layer.walls]
    return [
        _Site(wall, probe, spans.get(wall.id, ()), np.zeros(len(probe.along), dtype=np.bool_))
        for wall, probe in zip(layer.walls, probes, strict=True)
    ]


def _words(layer: SpatialLayer, plan: _Plan, texts: Sequence[TextPx], points: np.ndarray) -> list[list[str]]:
    """Chữ nằm trong từng phòng (`room_label_key`)."""
    words: list[list[str]] = [[] for _ in layer.rooms]
    for text, room in zip(texts, plan.rooms_at(points).tolist() if texts else [], strict=True):
        if room >= 0:
            words[room].append(room_label_key(text.text))
    return words


def _voids(layer: SpatialLayer, plan: _Plan, words: Sequence[Sequence[str]]) -> _Voids:
    """Ô thông tầng, giếng trời (tên phòng, hay chữ trong phòng chưa rõ tên), nơi có thang, và các phòng nhìn vào chúng.

    Phòng đã có tên khác mà chứa chữ "thông tầng" chỉ là ô khép chung: lan can của nó phải có nét bút làm chứng.
    """
    names = [room_label_key(room.name) for room in layer.rooms]
    marked = {k for k, text in enumerate(words) if any(map(_VOID.search, text))}
    void = {k for k, name in enumerate(names) if _VOID.search(name)}
    void |= {k for k in marked if layer.rooms[k].name.startswith(ROOM_USAGE_NAMES["other"])}
    well = {k for k, text in enumerate(words) if any(map(_LIGHT_WELL.search, (*text, names[k])))}
    seats = [(item.centre.x, item.centre.y) for item in layer.furniture if item.kind == "stair"]
    stairs = set(plan.rooms_at(np.array(seats, dtype=float)).tolist()) - {-1} if seats else set()
    stairs |= {k for k, room in enumerate(layer.rooms) if room.usage == "stairwell"}
    galleries = {k for k, room in enumerate(layer.rooms) if room.usage in _GALLERY}
    return _Voids(void, galleries - void, well | stairs | marked - void, galleries - void - well)


def _zones(
    layer: SpatialLayer, plan: _Plan, texts: Sequence[TextPx], words: Sequence[Sequence[str]], *, ground: bool
) -> list[_Zone]:
    """Vùng của từng phòng, thêm `none` ở cuối để chỉ số -1 (không phòng nào) tra được."""
    shares = _open_shares(plan, layer)
    house = ground or _is_house(texts)
    named = [
        _zone_of(room, said, share, house=house) for room, said, share in zip(layer.rooms, words, shares, strict=True)
    ]
    return [*named, "none"]


def settle_low_walls(
    layer: SpatialLayer,
    *,
    texts: Sequence[TextPx],
    page: PageRaster | None,
    scaling: Scaling,
    clock: Clock,
    ground: bool = False,
) -> SpatialLayer:
    """Lớp với lan can, tường rào đã hạ thấp và tường mặt ngoài nhà là `envelope` (docstring module).

    Chạy sau `merge_wall_runs`: gộp khúc sau bước này sẽ nối lại nhà với rào. Lớp không phòng nào đi ra nguyên vẹn:
    không biết đâu là nhà thì không hạ tường nào. `ground`: dự án đã biết đây là tầng trệt, khỏi cần chữ ±0.000.
    """
    if not layer.rooms or not layer.walls:
        return layer
    plan = _Plan(layer, page, scaling.build)
    centres = [scaling.point((t.box.x_min + t.box.x_max) / 2, (t.box.y_min + t.box.y_max) / 2) for t in texts]
    points = np.array([(p.x, p.y) for p in centres], dtype=float).reshape(-1, 2)
    words = _words(layer, plan, texts, points)
    ground = ground or is_ground(texts)
    zones, voids = _zones(layer, plan, texts, words, ground=ground), _voids(layer, plan, words)
    sites = _sites(layer, plan)
    notes = _notes(texts, [shapely.Point(p.x, p.y) for p in centres])
    note_rooms = [int(plan.rooms_at(np.array([[note.at.x, note.at.y]]))[0]) for note in notes]
    near = _note_walls(sites, zones, notes, note_rooms)
    _mark(sites, zones, near, _house_style(sites, zones, texts, notes, scaling.build, ground=ground), voids)
    if _promote(sites, zones):
        _mark(sites, zones, near, _house_style(sites, zones, texts, notes, scaling.build, ground=ground), voids)
    heights = _Heights(notes, note_rooms, ground)
    hosted: dict[str, list[Opening]] = {}
    for item in layer.openings:
        hosted.setdefault(item.wall_id, []).append(item)
    marks = [note.at for note in notes] + [
        shapely.Point(*point)
        for text, point in zip(texts, points, strict=True)
        if _PORCH.search(room_label_key(text.text))
    ]
    split = {
        site.wall.id: []
        if _is_stray(site, plan, marks)
        else _pieces(site, plan, hosted.get(site.wall.id, []), zones, heights, clock)
        for site in sites
    }
    moved = {item.id: item for pieces in split.values() for _, held, _ in pieces for item in held}
    rooms = [
        room.model_copy(update={"wall_ids": tuple(_touching(room.wall_ids, index, split))})
        for index, room in enumerate(layer.rooms)
    ]
    return layer.model_copy(
        update={
            "walls": tuple(wall for site in sites for wall, _, _ in split[site.wall.id]),
            "openings": tuple(moved[item.id] for item in layer.openings if item.id in moved),
            "rooms": tuple(rooms),
        }
    )


def _touching(
    wall_ids: Sequence[str], room: int, split: Mapping[str, list[tuple[Wall, list[Opening], set[int]]]]
) -> list[str]:
    """`wallIds` của phòng sau khi cắt: tường không cắt giữ id, tường cắt thì khúc kề phòng (không khúc nào kề: cả)."""
    found = []
    for wall_id in wall_ids:
        pieces = split.get(wall_id)
        if pieces is None:  # `check_integrity` chạy sau mới là chỗ bắt tham chiếu treo
            found.append(wall_id)
            continue
        found += [wall.id for wall, _, rooms in pieces if room in rooms] or [wall.id for wall, _, _ in pieces]
    return found
