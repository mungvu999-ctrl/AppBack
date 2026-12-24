"""Ô kín của tờ mái (`faces`) → mặt phẳng mái có độ dốc và cao độ (MAI-01).

Mỗi mặt là `z = cao - tan * (điểm · hướng nước)`. Ba nguồn bằng chứng, chắc trước yếu sau:

- **Nét chéo** (hip, khe) giữa hai mặt vuông hướng: hai mặt cùng cao độ dọc nét, nên góc của nét cho tỉ số hai độ dốc và
  cho cả chiều nước của mặt không có mũi tên. Hai mặt lưng nhau qua một nét thẳng là nóc: liền cao độ.
- **Chữ** độ dốc trong mặt (`i = 30°`, "MÁI NGÓI 30° / 49°") và cốt ("+6.900 mép mái"). OCR sót hơn nửa nhãn nhỏ, nên
  chữ chỉ bỏ phiếu cho cả cụm mặt đã nối bằng nét chéo; cụm không có chữ dốc lấy từ hiệu cốt nóc và cốt mép.
- Độ dốc ghi nhiều nhất trên tờ, cho cụm không có gì cả.
"""

import heapq
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import combinations, pairwise, product
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray
from shapely.geometry import Point, Polygon

from packages.domain.drawing_set.levels import parse_level
from packages.domain.drawing_set.titles import fold
from packages.vision.roofs.faces import DOWN, Face, Vec
from packages.vision.roofs.marks import NO_MARKS, HouseMarks, misread

__all__ = ["Edge", "Label", "Plane", "RoofText", "hip_ratio", "is_ridge", "roof_planes"]

type XY = tuple[float, float]

_OFFSET: Final = 5.0
_STEP: Final = 3.0
_MIN_EDGE: Final = 9.0
_AXIS_DEG: Final = 6.0
_SIGN_EDGE: Final = 25.0
"""Nét chéo ngắn hơn số px này là góc ô bị vát lúc đo, không phải hip hay khe."""
_NARROW: Final = 12.0
"""Ô gạch hẹp hơn hai lần số px này (~300 mm ở 1:100) là thân tường chắn mái, không phải mặt dốc."""
_SAME_LINE: Final = 120.0
"""mm: mép trên hay mép dưới của hai mặt cùng hướng thẳng hàng."""
_FALL: Final = math.tan(math.radians(2.0))
"""Dốc tới 2° (`i = 1%`, `2%`) là dốc thoát nước của mái bằng."""
_STEEPEST: Final = math.tan(math.radians(84.0))
_TAN_TOL: Final = 0.05
"""Hai trị số tan lệch dưới 5 % là một độ dốc (góc nét hip đo trên ảnh lệch tới ~0,7°)."""
_SNAP_DEG: Final = 1.5
_EVEN: Final = 0.12
"""Tỉ số hai dốc qua hip lệch dưới mức này là hai dốc bằng nhau: hip 45° vẽ ngắn (~70 px) đo lệch tới 3°."""
_LEVEL_TOL: Final = 120.0
"""mm: cốt ghi trên tờ khớp chiều cao suy từ mặt mái."""
_DIGIT_TOL: Final = 40.0
_MISREAD: Final = 0.3
_CRACK: Final = 60.0
"""mm: gạch chân của dấu cốt hay chẻ đôi mặt mái ngay dưới nó."""
_FOREIGN: Final = 0.15
"""Trọng số của cốt đặt trong mặt thuộc cụm khác: thường là của cụm kia, đôi khi người vẽ đặt nhờ chỗ."""
_KNOWN_TOL: Final = 35.0
"""mm: cốt suy từ mặt mái khớp cốt ghi trên mặt đứng, mặt cắt (đo trên ảnh lệch tới ~25 mm qua một mặt dài 7 m)."""
_DEGREE_TOL: Final = 0.4
"""Độ: dốc suy từ hai cốt khớp một dốc ghi bằng chữ."""
_SURE_LEVEL: Final = 0.9
"""Độ tin OCR từ đó một cốt đọc một lần được coi là chắc: 13 cốt mép, nóc đọc sai trên 201 tờ đều dưới 0,9."""
_SURE_SLOPE: Final = 0.85
"""Như trên cho chữ độ dốc: 13 trên 15 chữ đọc sai dưới mức này, hai chữ còn lại là dốc thoát nước."""
_SPAN_TOL: Final = 60.0
"""mm: cốt nóc và cốt mép cùng khớp tới mức này thì độ dốc giữa chúng đúng tới ~1° trên mặt dài từ 3 m."""
_SCRAP: Final = 0.05
"""Phần nhỏ hơn 5 % diện tích cụm (mẩu mặt bị nét khác cắt rời) không đủ để nghi độ dốc của cả cụm."""
_EAVE_OUT: Final = 1200.0
"""mm: độ đua lớn nhất từ mặt tường ra mép mái."""
_MIN_RUN: Final = 500.0
"""mm: mặt ngắn hơn thì hiệu hai cốt không cho độ dốc đủ chính xác."""
_NEAR: Final = 2500.0
"""mm: cốt mép mái ghi ở ngoài mép tới chừng này vẫn là của mặt đó."""
_SLOPE_TEXT: Final = re.compile(r"(?<![\d.,])(\d{1,2}(?:[.,]\d)?)\s*[°º*\"]|(?:=|D.C)\s*(\d{2}(?:[.,]\d)?)\s*[°º*O]?$")
_WORD: Final = re.compile(r"[^\W\d_]{2}")
_CAPTION: Final = re.compile(r"[^\W\d_]{4}")
"""Chữ kèm đủ dài để tin: OCR hay để sót vài ký tự ("ai", "m") của "mép mái" bị nét gạch cắt ngang."""
_LEVEL_TEXT: Final = re.compile(r"[+-]\s?\d{1,2}[.,](?:\d{3}|\d{2}(?!\d))")
_RIDGE: Final = re.compile(
    r"\bD\w?[NR]?[HLK] ?MAI|\w?IN[HLK]\w? ?\.?(?:MAI|M\w|CO|CU|CHOI|NOC|N\wC)|\bN\wC\b|EP CA|RIDGE"
)
_EAVE: Final = re.compile(r"\b[MN]?EP|EPMA|ME[PN] ?MA|\bCHAN\b|\bEAVE|\bHIEN\b")

_CAP: Final = re.compile(r"\bMAI BANG\b(?! TUM)")
_STEEP: Final = math.tan(math.radians(60.0))
"""Dốc trên 60° là sườn Mansard: đỉnh sườn là mép mặt mái bằng, có cốt "mái bằng" ghi giữa mặt bằng ấy."""
_CAP_REACH: Final = 12000.0
_OTHER: Final = re.compile(r"BANG|BTCT|\bXE\b|\bSAN\b|TUM|PERGOLA|GIAN|\bXOI\b")
"""Chữ kèm cốt nói về thứ khác: mái bằng, sàn, sân, giàn. Cốt ấy không bỏ phiếu cho mái dốc."""


@dataclass(frozen=True, slots=True)
class RoofText:
    """Một dòng chữ OCR, hộp của nó (px, cùng hệ với mặt mái) và độ tin của bộ nhận dạng."""

    text: str
    box: tuple[float, float, float, float]
    confidence: float = 1.0


@dataclass(frozen=True, slots=True)
class Label:
    """Một cốt trên tờ mái: cao độ (mm), điểm đặt (mm tờ), vai `"ridge"`/`"eave"`/`"cap"` (mái
    bằng trên đỉnh) theo chữ kèm (`None` khi không rõ), số lần đọc ra cùng trị số, và OCR có chắc không
    (`_SURE_LEVEL`)."""

    z: float
    at: XY
    role: str | None
    reads: int = 1
    sure: bool = True


@dataclass(frozen=True, slots=True)
class Edge:
    """Cạnh chung hai mặt `i`, `j` (mm tờ): hai đầu `a`, `b` và pháp tuyến từ `i` sang `j`. `j = -1`: ngoài mái."""

    i: int
    j: int
    a: XY
    b: XY
    normal: XY

    @property
    def length(self) -> float:
        """Chiều dài cạnh (mm)."""
        return math.dist(self.a, self.b)

    @property
    def along(self) -> XY:
        """Véc-tơ đơn vị dọc cạnh."""
        return (self.b[0] - self.a[0]) / self.length, (self.b[1] - self.a[1]) / self.length

    @property
    def diagonal(self) -> bool:
        """Cạnh lệch cả hai trục trang hơn `_AXIS_DEG`."""
        return min(abs(v) for v in self.along) > math.sin(math.radians(_AXIS_DEG))


@dataclass(slots=True)
class Plane:
    """Một mặt mái (mm tờ, y xuống dưới): các ô của nó, hướng nước `down`, `tan` dốc, và `top` = cao độ (mm) của mặt
    phẳng tại gốc toạ độ; `marked` có mũi tên riêng, `group` là cụm mặt liền cao độ, `level` đã neo được vào cốt thật
    chưa."""

    shape: Polygon
    down: Vec
    tan: float = 0.0
    top: float = 0.0
    marked: bool = False
    group: int = -1
    level: bool = False
    doubts: frozenset[str] = frozenset({"level"})
    """Điều chưa có bằng chứng thứ hai: `"level"` (cao độ), `"pitch"` (độ dốc)."""


def _label_map(faces: Sequence[Face]) -> NDArray[np.int32]:
    """Ảnh số thứ tự mặt (`-1` ngoài mọi mặt), px của tờ; mặt lớn vẽ trước nên mặt nhỏ nằm trong nó không bị che."""
    width, height = (int(max(face.polygon.bounds[k] for face in faces)) + 16 for k in (2, 3))
    labels = np.full((height, width), -1, dtype=np.int32)
    for index in sorted(range(len(faces)), key=lambda k: -faces[k].polygon.area):
        cell = faces[index].polygon
        rings = [np.round(np.asarray(ring.coords)).astype(np.int32) for ring in (cell.exterior, *cell.interiors)]
        cv2.fillPoly(labels, rings, (index,))
    return labels


def _pieces(labels: NDArray[np.int32], index: int, a: NDArray[np.float64], b: NDArray[np.float64]) -> list[Edge]:
    """Các đoạn của cạnh `a`-`b` thuộc mặt `index`, cắt theo mặt nằm bên kia (px)."""
    length = float(np.hypot(*(b - a)))
    if length < _MIN_EDGE:
        return []
    along = (b - a) / length
    normal = np.array([-along[1], along[0]])
    points = a + np.arange(_STEP / 2, length, _STEP)[:, None] * along

    def seen(side: float, reach: float) -> NDArray[np.int32]:
        """Mặt ở cách cạnh `reach` px về phía `side`."""
        at = np.round(points + normal * side * reach).astype(int)
        ok = (at[:, 0] >= 0) & (at[:, 1] >= 0) & (at[:, 0] < labels.shape[1]) & (at[:, 1] < labels.shape[0])
        return np.where(ok, labels[at[:, 1].clip(0, labels.shape[0] - 1), at[:, 0].clip(0, labels.shape[1] - 1)], -1)

    side = 1.0 if (seen(-1.0, _OFFSET) == index).mean() >= (seen(1.0, _OFFSET) == index).mean() else -1.0
    near = seen(side, _OFFSET)
    other = np.where(near < 0, seen(side, 2 * _OFFSET), near)
    cuts = [0, *(np.flatnonzero(np.diff(other)) + 1).tolist(), len(other)]
    out: list[Edge] = []
    for first, last in pairwise(cuts):
        p, q = a + along * first * _STEP, a + along * min(last * _STEP, length)
        if other[first] != index and math.dist(p, q) >= _MIN_EDGE:
            ends = (float(p[0]), float(p[1])), (float(q[0]), float(q[1]))
            out.append(Edge(index, int(other[first]), *ends, (float(normal[0] * side), float(normal[1] * side))))
    return out


def _edges(faces: Sequence[Face]) -> list[Edge]:
    """Mọi cạnh của các mặt (px); cạnh chung hai mặt chỉ ghi một lần, theo mặt số nhỏ."""
    labels = _label_map(faces)
    out: list[Edge] = []
    for index, face in enumerate(faces):
        for ring in (face.polygon.exterior, *face.polygon.interiors):
            points = np.asarray(ring.simplify(0.8).coords)
            for a, b in pairwise(points):
                out += [edge for edge in _pieces(labels, index, a, b) if edge.j < 0 or edge.j > index]
    return out


def _dot(a: XY, b: XY) -> float:
    """Tích vô hướng."""
    return a[0] * b[0] + a[1] * b[1]


def hip_ratio(edge: Edge, down_i: Vec, down_j: Vec) -> float | None:
    """`tan_j / tan_i` để hai mặt vuông hướng cùng cao độ dọc nét chéo; `None` khi nét không thể là hip hay khe."""
    if not edge.diagonal or _dot(down_i, down_j) != 0:
        return None
    first, second = _dot(edge.along, down_i), _dot(edge.along, down_j)
    if first * second <= 0:
        return None
    ratio = first / second
    return 1.0 if abs(ratio - 1) <= _EVEN else ratio


def is_ridge(edge: Edge, down_i: Vec, down_j: Vec) -> bool:
    """Hai mặt lưng nhau qua cạnh ngang hướng nước: nóc mái."""
    return not edge.diagonal and _dot(edge.normal, down_i) < -0.9 and _dot(edge.normal, down_j) > 0.9


class _Votes:
    """Phiếu (px cạnh) cho chiều nước của mặt chỉ biết trục gạch lợp, từ các mặt `known` đã biết hướng."""

    def __init__(self, faces: Sequence[Face], edges: Sequence[Edge], known: dict[int, Vec]) -> None:
        """`known` được tầng gọi thêm dần."""
        self.faces, self.edges, self.known = faces, edges, known

    def options(self, index: int) -> list[Vec]:
        """Hai chiều có thể của mặt theo trục gạch lợp."""
        return [vec for vec in DOWN if (vec[0] != 0) == (self.faces[index].hatch == "x")]

    def hip(self, index: int) -> Counter[Vec]:
        """Từ các nét chéo với mặt đã biết hướng."""
        votes: Counter[Vec] = Counter()
        for edge in self.edges:
            known = self._across(edge, index)
            for vec in self.options(index):
                if known is not None and hip_ratio(edge, vec, known) is not None:
                    votes[vec] += round(edge.length)
        return votes

    def eave(self, index: int) -> Counter[Vec]:
        """Từ mép ngoài vuông với hướng nước."""
        votes: Counter[Vec] = Counter()
        for edge in self.edges:
            if edge.i == index and edge.j < 0 and not edge.diagonal:
                votes.update({vec: round(edge.length) for vec in self.options(index) if _dot(edge.normal, vec) > 0.9})
        return votes

    def ridge(self, index: int) -> Counter[Vec]:
        """Từ nóc với mặt lưng đã biết hướng."""
        votes: Counter[Vec] = Counter()
        for edge in self.edges:
            known = self._across(edge, index)
            for vec in self.options(index):
                if known is not None and is_ridge(edge, *((vec, known) if edge.i == index else (known, vec))):
                    votes[vec] += round(edge.length)
        return votes

    def _across(self, edge: Edge, index: int) -> Vec | None:
        """Hướng đã biết của mặt bên kia cạnh `edge` của mặt `index`."""
        if index not in (edge.i, edge.j):
            return None
        return self.known.get(edge.j if edge.i == index else edge.i)


def _directions(faces: Sequence[Face], edges: Sequence[Edge], texts: Sequence[RoofText]) -> dict[int, Vec]:
    """Hướng nước từng mặt: mũi tên hợp với gạch lợp; mặt không có mũi tên thì suy theo nét chéo với mặt đã biết, rồi
    theo mép ngoài (nước chảy ra mép), rồi theo nóc. Mặt không gạch lợp, không nét chéo và không ghi độ dốc mái (mái
    bằng, sân, khung bao) không có hướng."""
    sloped = {index for edge in edges if edge.diagonal and edge.j >= 0 for index in (edge.i, edge.j)}
    marks = [Point((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2) for t in texts if _tans(t.text)]
    sloped |= {index for index, face in enumerate(faces) if any(face.polygon.contains(mark) for mark in marks)}
    known: dict[int, Vec] = {}
    for index, face in enumerate(faces):
        fits = face.arrow is not None and face.hatch in ("x" if face.arrow[0] else "y", None)
        if face.arrow is not None and fits and (face.hatch or index in sloped):
            known[index] = face.arrow
    wide = {i for i, face in enumerate(faces) if not face.polygon.buffer(-_NARROW).is_empty}
    pending = {i for i, face in enumerate(faces) if face.hatch and i in wide and i not in known}
    votes = _Votes(faces, edges, known)
    for rule in (votes.hip, votes.eave, votes.hip, votes.ridge, votes.hip):
        progress = True
        while progress and pending:
            progress = False
            for index in sorted(pending, key=lambda k: -faces[k].polygon.area):
                ranked = rule(index).most_common(2)
                if ranked and ranked[0][1] > 0 and (len(ranked) < 2 or ranked[0][1] > 1.5 * ranked[1][1]):
                    known[index] = ranked[0][0]
                    pending.discard(index)
                    progress = True
    return known


def _spread(size: int, links: Sequence[tuple[float, int, int]], join: Callable[[int, int], None]) -> list[list[int]]:
    """Các cụm `0..size-1` nối bằng `links` `(độ dài, i, j)`, đi từ mặt đầu cụm theo cạnh dài nhất trước; gọi
    `join(đã có, mới)` mỗi lần thêm một mặt. Cạnh dài cho góc và cao độ chính xác nhất nên phải được đi trước."""
    near: defaultdict[int, list[tuple[float, int]]] = defaultdict(list)
    for length, i, j in links:
        near[i].append((length, j))
        near[j].append((length, i))
    seen: set[int] = set()
    groups: list[list[int]] = []
    for start in range(size):
        if start in seen:
            continue
        group: list[int] = []
        heap = [(0.0, start, start)]
        while heap:
            _, source, target = heapq.heappop(heap)
            if target in seen:
                continue
            seen.add(target)
            if target != source:
                join(source, target)
            group.append(target)
            for length, other in near[target]:
                if other not in seen:
                    heapq.heappush(heap, (-length, target, other))
        groups.append(group)
    return groups


def _tans(text: str) -> list[float]:
    """Tan của các độ dốc mái ghi trong một dòng chữ ("i = 30°", "=25", "MÁI NGÓI 30° / 49°"), bỏ dốc thoát nước."""
    found = (
        math.tan(math.radians(float((m[1] or m[2]).replace(",", ".")))) for m in _SLOPE_TEXT.finditer(text.strip())
    )
    return [tan for tan in found if _FALL < tan < _STEEPEST]


def _role(text: str) -> str | None:
    """Vai của cốt theo chữ kèm; OCR méo dấu và nguyên âm nên khớp lỏng."""
    folded = fold(text)
    if _CAP.search(folded):
        return "cap"
    return "ridge" if _RIDGE.search(folded) else "eave" if _EAVE.search(folded) else None


def _labels(texts: Sequence[RoofText], mm: float) -> list[Label]:
    """Các cốt trên tờ; chữ kèm là phần còn lại của dòng, hay dòng ngay dưới số."""
    out: list[Label] = []
    for item in texts:
        found = _LEVEL_TEXT.search(item.text)
        value = None if found is None else parse_level(found[0])
        if found is None or value is None:
            continue
        x0, y0, x1, y1 = item.box
        height = y1 - y0
        below = [
            other.text
            for other in texts
            if other is not item
            and _WORD.search(other.text)
            and other.box[0] < x1
            and other.box[2] > x0
            and 0 < other.box[1] - y0 < 1.8 * height
        ]
        words = " ".join([_LEVEL_TEXT.sub("", item.text), *below])
        role = _role(words)
        if role is None and (_OTHER.search(fold(words)) or (_CAPTION.search(words) and "MA" not in fold(words))):
            continue
        label = Label(value * 1000, ((x0 - height / 2) * mm, y1 * mm), role, sure=item.confidence >= _SURE_LEVEL)
        twin = next((k for k in out if k.z == label.z and math.dist(k.at, label.at) < 2 * height * mm), None)
        if twin is None:
            out.append(label)
        else:  # cốt được đọc hai lần (bộ dò và ô cạnh tam giác): một phiếu, nhưng chắc hơn
            out[out.index(twin)] = replace(twin, role=twin.role or label.role, reads=2, sure=True)
    return out


def _extent(plane: Plane) -> tuple[float, float]:
    """`(thấp, cao)`: khoảng `điểm · hướng nước` của mặt, tính từ mép trên xuống mép dưới."""
    x0, y0, x1, y1 = plane.shape.bounds
    values = [_dot((x, y), plane.down) for x, y in ((x0, y0), (x1, y1))]
    return min(values), max(values)


def _aligned(a: Plane, b: Plane) -> bool:
    """Hai ô cùng hướng nước, cùng mép trên và mép dưới: hai phần nhìn thấy của một mặt mái. Người vẽ cho mỗi mặt một
    mũi tên, nên hai ô đều có mũi tên là hai mặt."""
    return not (a.marked and b.marked) and _level_with(a, b)


def _level_with(a: Plane, b: Plane) -> bool:
    """Hai ô cùng hướng nước, cùng đường mép trên và cùng đường mép dưới."""
    return a.down == b.down and all(
        abs(first - second) <= _SAME_LINE for first, second in zip(_extent(a), _extent(b), strict=True)
    )


class _Solver:
    """Giải độ dốc và cao độ của các mặt đã biết hướng; giữ dữ liệu chung của hai bước."""

    def __init__(
        self,
        planes: Sequence[Plane],
        edges: Sequence[Edge],
        texts: Sequence[RoofText],
        mm: float,
        marks: HouseMarks = NO_MARKS,
    ) -> None:
        """`planes`, `edges` theo mm tờ; `texts` còn theo px; `marks` là số ghi ở mặt đứng, mặt cắt."""
        self.planes, self.labels, self.marks = planes, _labels(texts, mm), marks
        self.hips = [
            (edge, ratio)
            for edge in edges
            if (ratio := hip_ratio(edge, planes[edge.i].down, planes[edge.j].down)) is not None
        ]
        # nét vẽ đè (má cửa mái, viền) chạy theo chiều dốc giữa hai phần của một mặt: liền dốc, liền cao độ
        self.hips += [
            (edge, 1.0)
            for edge in edges
            if _aligned(planes[edge.i], planes[edge.j]) and abs(_dot(edge.along, planes[edge.i].down)) > 0.9
        ]
        self.twins = [(i, j) for i, j in combinations(range(len(planes)), 2) if _aligned(planes[i], planes[j])]
        self.abreast = [(edge.i, edge.j) for edge in edges if _level_with(planes[edge.i], planes[edge.j])]
        self.ridges = [edge for edge in edges if is_ridge(edge, planes[edge.i].down, planes[edge.j].down)]
        self.notes: list[tuple[int, list[float], float]] = []
        self.sure_tans: list[float] = []
        for item in texts:
            values = _tans(item.text)
            centre = Point((item.box[0] + item.box[2]) / 2 * mm, (item.box[1] + item.box[3]) / 2 * mm)
            if values and planes:
                gaps = [plane.shape.distance(centre) for plane in planes]
                index = min(range(len(planes)), key=gaps.__getitem__)
                if gaps[index] <= _NEAR:
                    self.notes.append((index, values, 1.0 if gaps[index] == 0 else 0.5))
                    self.sure_tans += values if item.confidence >= _SURE_SLOPE else []
        self.used: Counter[int] = Counter()
        self.valleys = [
            edge
            for edge in edges
            if not edge.diagonal
            and _dot(edge.normal, planes[edge.i].down) > 0.9
            and _dot(edge.normal, planes[edge.j].down) < -0.9
        ]
        self.touching = [edge for edge in edges if not edge.diagonal]
        lee = [edge for edge in self.touching if edge not in self.ridges]
        self.covered = {e.i for e in lee if _dot(e.normal, planes[e.i].down) < -0.9}
        self.covered |= {e.j for e in lee if _dot(e.normal, planes[e.j].down) > 0.9}
        self.owner = [
            next((k for k, plane in enumerate(planes) if plane.shape.distance(Point(label.at)) <= _CRACK), None)
            for label in self.labels
        ]
        self.kin = [{edge.i, edge.j} for edge in (*self.ridges, *(edge for edge, _ in self.hips))]

    def _mine(self, number: int, index: int) -> bool:
        """Cốt `number` có thể là của mặt `index`: ghi trong chính nó, trong mặt giáp nó qua nóc hay hip, hay ngoài
        mái."""
        owner = self.owner[number]
        return owner in (None, index) or {owner, index} in self.kin

    def slopes(self) -> set[int]:
        """Đặt `tan` cho mọi mặt; trả các mặt không suy được độ dốc."""
        ratio = dict.fromkeys(range(len(self.planes)), 1.0)
        links = {(edge.i, edge.j): value for edge, value in self.hips}

        def join(source: int, target: int) -> None:
            """Tỉ số của mặt mới theo cạnh vừa đi."""
            step = links[(source, target)] if (source, target) in links else 1 / links[(target, source)]
            ratio[target] = ratio[source] * step

        ordered = sorted(self.hips, key=lambda item: item[0].length)  # cặp có nhiều nét: nét dài nhất ghi đè sau cùng
        links = {(edge.i, edge.j): value for edge, value in ordered}
        groups = _spread(len(self.planes), [(edge.length, edge.i, edge.j) for edge, _ in self.hips], join)
        base: dict[int, float] = {}  # dốc gốc theo thứ tự cụm
        proven: list[float] = []  # độ của các dốc lấy từ hiệu hai cốt
        for number, group in enumerate(groups):
            if (levelled := self._levelled(group, ratio)) is not None:
                base[number] = levelled
                proven += [math.degrees(math.atan(levelled * ratio[index])) for index in group]
        for rule in (self._noted, self._opposed, self._raised):
            for number, group in enumerate(groups):
                if number not in base and (value := rule(group, ratio)) is not None:
                    base[number] = value
        self.pitched = [(group, number in base) for number, group in enumerate(groups)]  # có dốc riêng hay đi mượn
        home = {index: number for number, group in enumerate(groups) for index in group}
        ridges, touching = (
            [(edge.i, edge.j) for edge in sorted(near, key=lambda edge: -edge.length)]
            for near in (self.ridges, self.touching)
        )
        for pairs in (ridges, self.twins, touching):
            for pair in pairs:
                for here, there in (pair, pair[::-1]):
                    if home[here] not in base and home[there] in base:
                        base[home[here]] = base[home[there]] * ratio[there] / ratio[here]
        written = [math.degrees(math.atan(value)) for _, values, _ in self.notes for value in values] + proven
        areas: dict[float, float] = defaultdict(float)
        for number, value in base.items():
            for index in groups[number]:
                areas[round(math.degrees(math.atan(value * ratio[index])), 0)] += self.planes[index].shape.area
        missing: set[int] = set()
        for number, group in enumerate(groups):
            if number not in base and not areas:
                missing.update(group)
                continue
            start = base.get(number) or math.tan(math.radians(max(areas, key=areas.__getitem__))) / ratio[group[0]]
            for index in group:
                degrees = math.degrees(math.atan(start * ratio[index]))
                close = min(written, key=lambda value: abs(value - degrees), default=degrees)
                snapped = close if abs(close - degrees) <= _SNAP_DEG else degrees
                self.planes[index].tan = math.tan(math.radians(round(snapped, 1)))
        return missing

    def _noted(self, group: Sequence[int], ratio: dict[int, float]) -> float | None:
        """Độ dốc gốc của cụm hợp với nhiều chữ nhất. Chữ có hai trị số ("30° / 49°") được cộng khi trị số kia đúng là
        dốc của một mặt khác trong cụm."""
        notes = [note for note in self.notes if note[0] in group]

        def fits(value: float, tan: float) -> bool:
            """Hai tan là một độ dốc."""
            return abs(value - tan) <= _TAN_TOL * tan

        def score(base: float) -> float:
            """Điểm phiếu của một độ dốc gốc."""
            total = 0.0
            for index, values, weight in notes:
                if any(fits(value, base * ratio[index]) for value in values):
                    total += weight
                    total += weight * sum(any(fits(v, base * ratio[k]) for k in group) for v in values) / 4
            return total

        bases = [value / ratio[index] for index, values, _ in notes for value in values]
        return max(bases, key=score, default=None)

    def _opposed(self, group: Sequence[int], ratio: dict[int, float]) -> float | None:
        """Độ dốc gốc của cụm không có chữ dốc nằm đối lưng qua nóc với một mặt có chữ (mái lệch, hai mái dốc khác
        nhau): hai mép ngang nhau. Chỉ nhận khi cốt mép ghi cạnh mặt này cộng chiều cao mặt kia ra đúng một cốt ghi trên
        mặt đứng, mặt cắt."""
        slopes = {index: value for index, values, _ in self.notes for value in values}
        for edge in self.ridges:
            for here, there in ((edge.i, edge.j), (edge.j, edge.i)):
                if here not in group or there in group or there not in slopes:
                    continue
                (low, high), (top, foot) = _extent(self.planes[here]), _extent(self.planes[there])
                rise = slopes[there] * (foot - top)
                if any(own and self._known(z + rise) for z, own, _ in self._heights_of(here, ("eave",))):
                    return rise / (high - low) / ratio[here]
        return None

    def _agreeing(self, index: int) -> int:
        """Số chữ trên tờ mái ghi đúng độ dốc của mặt `index` (sau khi giải),
        cộng một khi OCR chắc về một chữ ấy, và một khi mặt đứng, mặt cắt cũng ghi độ dốc ấy."""
        degrees = math.degrees(math.atan(self.planes[index].tan))
        noted = sum(
            any(abs(math.degrees(math.atan(value)) - degrees) <= _SNAP_DEG for value in values)
            for _, values, _ in self.notes
        ) + any(abs(math.degrees(math.atan(value)) - degrees) <= _SNAP_DEG for value in self.sure_tans)
        return noted + any(abs(value - degrees) <= _SNAP_DEG for value in self.marks.degrees)

    def _levelled(self, group: Sequence[int], ratio: dict[int, float]) -> float | None:
        """Độ dốc gốc của cụm suy từ hiệu cốt nóc và cốt mép khi chữ dốc của cụm mâu thuẫn với chính hai cốt ấy.

        Chỉ xét cụm có không quá một chữ dốc đồng ý với nhau. Dốc mới phải là chữ ấy đọc sai một ký tự (cả hai cốt
        ghi trên tờ mái, hay chữ chỉ thừa dấu chấm: "60" → "6.0"), hoặc là một độ dốc ghi trên mặt đứng, mặt cắt; và
        phải khớp nhiều cốt hơn dốc đang ghi. Mặt có mép trên khuất dưới mái khác (`covered`) thì bỏ qua: bề ngang nhìn
        thấy ngắn hơn bề ngang thật.
        """
        notes = [(index, value) for index, values, _ in self.notes if index in group for value in values]
        current = self._noted(group, ratio)
        if current is None or sum(abs(v / ratio[k] - current) <= _TAN_TOL * current for k, v in notes) > 1:
            return None
        found: list[tuple[int, float]] = []
        for index in group:
            low, high = _extent(self.planes[index])
            if high - low < _MIN_RUN or index in self.covered:
                continue
            tops, eaves = self._heights_of(index, ("ridge", "cap")), self._heights_of(index, ("eave",))
            for top, bottom in product(tops, eaves):
                tan = (top[0] - bottom[0]) / (high - low)
                if not _FALL < tan < _STEEPEST:
                    continue
                base = tan / ratio[index]
                if self._plausible(base, ratio, notes, both=top[1] and bottom[1]):
                    found.append((top[1] + top[2] + bottom[1] + bottom[2], base))
                elif abs(base - current) <= _TAN_TOL * current:
                    return None
        return max(found)[1] if found else None

    def _plausible(
        self, base: float, ratio: dict[int, float], notes: Sequence[tuple[int, float]], *, both: bool
    ) -> bool:
        """Dốc gốc `base` giải thích được chữ dốc đọc sai, hay trùng dốc ghi ở mặt đứng (xem `_levelled`)."""
        for index, value in notes:
            degrees, text = math.degrees(math.atan(base * ratio[index])), f"{math.degrees(math.atan(value)):.1f}"
            text = text.removesuffix(".0") if both else text
            if abs(value - base * ratio[index]) <= _TAN_TOL * value:
                return False
            if (both and misread(text, degrees, _DEGREE_TOL)) or abs(float(text) * 10 - degrees) <= 2 * _DEGREE_TOL:
                return True
            if any(abs(known - degrees) <= _DEGREE_TOL for known in self.marks.degrees):
                return True
        return False

    def _heights_of(self, index: int, roles: tuple[str, ...]) -> list[tuple[float, bool, bool]]:
        """`(cốt, ghi cạnh mặt này trên tờ mái, ghi ở mặt đứng)` có thể là cốt nóc hay mép của mặt `index`."""
        shape = self.planes[index].shape
        own = {
            label.z
            for number, label in enumerate(self.labels)
            if label.role in roles
            and self._mine(number, index)
            and shape.distance(Point(label.at)) <= (_CAP_REACH if label.role == "cap" else _NEAR)
        }
        return [(z, z in own, z in self.marks.levels) for z in own | set(self.marks.levels)]

    def _raised(self, group: Sequence[int], ratio: dict[int, float]) -> float | None:
        """Độ dốc gốc từ một cốt nóc và một cốt mép cùng của một mặt: hiệu cốt chia quãng ngang."""
        for index in sorted(group, key=lambda k: -self.planes[k].shape.area):
            shape = self.planes[index].shape
            low, high = _extent(self.planes[index])
            near = sorted(
                (shape.distance(Point(label.at)), label.z, str(label.role))
                for number, label in enumerate(self.labels)
                if self._mine(number, index)
            )
            tops = [z for gap, z, role in near if role == "ridge" and gap <= _NEAR]
            eaves = [z for gap, z, role in near if role == "eave" and gap <= _NEAR]
            if tops and eaves and _FALL < (tan := (tops[0] - eaves[0]) / (high - low)) < _STEEPEST:
                return tan / ratio[index]
        return None

    def heights(self, skip: set[int]) -> None:
        """Đặt `top`, `group` cho mọi mặt: liền cao độ qua hip, khe và nóc, rồi neo từng cụm vào cốt."""
        planes = self.planes
        links = sorted([edge for edge, _ in self.hips] + self.ridges, key=lambda edge: edge.length)
        links = [edge for edge in links if edge.i not in skip and edge.j not in skip]
        between = {frozenset((edge.i, edge.j)): edge for edge in links}

        def join(source: int, target: int) -> None:
            """Cao độ mặt mới bằng mặt đã có tại giữa cạnh chung."""
            edge = between[frozenset((source, target))]
            middle = ((edge.a[0] + edge.b[0]) / 2, (edge.a[1] + edge.b[1]) / 2)
            z = planes[source].top - planes[source].tan * _dot(middle, planes[source].down)
            planes[target].top = z + planes[target].tan * _dot(middle, planes[target].down)

        groups = _spread(len(planes), [(edge.length, edge.i, edge.j) for edge in links], join)
        groups.sort(key=lambda group: -sum(planes[k].shape.area for k in group))
        for number, group in enumerate(groups):
            for index in group:
                planes[index].group = number
        self._settle([group for group in groups if not skip & set(group)])

    def _lift(self, group: Sequence[int], base: float, labels: Sequence[Label] = (), host: int | None = None) -> None:
        """Dời cả cụm lên `base` theo các cốt `labels`, theo mặt bên cạnh `host`, hay theo cốt trên mặt đứng; từ đây cao
        độ của nó là cốt thật."""
        for index in group:
            self.planes[index].top += base
            self.planes[index].level = True
        doubts = self._doubts(group, labels, host)
        for index in group:
            self.planes[index].doubts = doubts

    def _settle(self, groups: Sequence[Sequence[int]]) -> None:
        """Neo các cụm (lớn trước) vào cốt thật.

        Cụm có phiếu mạnh nhất chọn trước: một cốt chỉ dùng cho một cụm, nên cụm ở xa đường nóc hay đường mép mà cốt
        chỉ vào không được lấy mất của cụm đúng. Cụm hết phiếu thì theo cụm bên cạnh, rồi theo cốt trên mặt
        đứng (`_known_pair`).
        """
        waiting = list(groups)
        while waiting:
            scored = [(found, -k) for k, group in enumerate(waiting) if (found := self._anchor(group)) is not None]
            if not scored:
                break
            (_, base), k = max(scored)
            group = waiting.pop(-k)
            pair = self._known_pair(group, base)
            if pair is None:
                self._lift(group, base, self._take(group, base))
            else:
                self._lift(group, pair)
        waiting = [group for group in waiting if all(self.planes[k].tan > 0 for k in group)]
        rules = (self._valley_lift, self._twin_lift, self._mirror_lift, self._dormer_lift)
        while hosted := next(((k, lift) for rule, k in product(rules, waiting) if (lift := rule(k)) is not None), None):
            group, (base, host) = hosted
            self._lift(group, base, host=host)
            waiting = [other for other in waiting if other is not group]
        for group in waiting:
            if (pair := self._known_pair(group)) is not None:
                self._lift(group, pair)
            elif group is groups[0] and (crest := self._highest(group)) is not None:
                self._lift(group, crest)
                for index in group:
                    self.planes[index].doubts |= {"level"}

    def _marks_of(self, group: Sequence[int]) -> tuple[list[float], list[float]]:
        """`(cốt nóc, cốt mép)` của các mặt trong cụm, tính từ `top` hiện tại."""
        spans = [(self.planes[k], *_extent(self.planes[k])) for k in group]
        return [p.top - p.tan * low for p, low, _ in spans], [p.top - p.tan * high for p, _, high in spans]

    def _known(self, height: float) -> bool:
        """Cốt có ghi trên mặt đứng, mặt cắt."""
        return any(abs(height - level) <= _KNOWN_TOL for level in self.marks.levels)

    def _known_pair(self, group: Sequence[int], base: float | None = None) -> float | None:
        """Độ dời đưa **cả** nóc cao nhất **lẫn** một mép của cụm trùng cốt ghi trên mặt đứng, mặt cắt.

        Hiệu hai cốt phải đúng bằng độ dốc nhân bề ngang nên khớp ngẫu nhiên là hiếm; hai cách khớp khác nhau thì bỏ.
        `base`: độ dời đang có theo cốt trên tờ mái. Khi ấy chỉ thay nếu theo `base` không mép, không nóc nào có trên
        mặt đứng, và cốt trên tờ mái đúng là cốt mới bị đọc sai một chữ số, hay nằm trong mặt của cụm khác.
        """
        ridges, eaves = self._marks_of(group)
        top = max(ridges)
        if base is not None and self._known(top + base):
            return None
        found = [
            level - top
            for level in self.marks.levels
            if any(self._known(eave + level - top) for eave in eaves if top - eave > _KNOWN_TOL)
        ]
        if base is not None:
            found = [lift for lift in found if self._explains(group, base, lift)]
        close = bool(found) and max(found) - min(found) <= _KNOWN_TOL
        return found[0] if close else None

    def _highest(self, group: Sequence[int]) -> float | None:
        """Độ dời đưa nóc của mái chính không có cốt lên cốt cao nhất trên mặt đứng, mặt cắt, nếu khi ấy có một cốt ở
        chỗ đỉnh tường (mép mái lùi vào một độ đua). Chỉ là phỏng đoán tốt nhất: tầng gọi vẫn giữ nghi ngờ."""
        ridges, _ = self._marks_of(group)
        lift = max(self.marks.levels, default=0.0) - max(ridges)
        spans = [(self._marks_of([k])[1][0] + lift, self.planes[k].tan) for k in group]
        for eave, tan in spans:
            if any(-_KNOWN_TOL <= level - eave <= _EAVE_OUT * tan for level in self.marks.levels[:-1]):
                return lift
        return None

    def _explains(self, group: Sequence[int], base: float, lift: float) -> bool:
        """Cốt đã neo cụm ở `base` là cốt thật (theo `lift`) đọc sai một chữ số, hay nằm trong mặt của cụm khác."""
        used = {number for value, _, number in self._votes_of(group) if abs(value - base) <= _LEVEL_TOL}
        own = [self.labels[number].z / 1000 for number in used if self.owner[number] in (None, *group)]
        return all(misread(f"{z:.3f}", z + (lift - base) / 1000, _KNOWN_TOL / 1000) for z in own)

    def _doubts(self, group: Sequence[int], labels: Sequence[Label], host: int | None) -> frozenset[str]:
        """Điều chưa có bằng chứng thứ hai trong cụm đã neo theo `labels`, hay theo mặt `host` của cụm khác.

        Cao độ chắc khi nóc trùng cốt trên mặt đứng, hay cốt neo nó được OCR chắc (`Label.sure`), có trên mặt đứng, hay
        khớp với một cốt thứ hai; cụm theo mặt bên cạnh thì chắc bằng mặt ấy. Độ dốc: `_sure_slopes`.
        """
        firm = len({label.z for label in labels}) > 1 or any(label.sure or self._known(label.z) for label in labels)
        hosted = host is not None and "level" not in self.planes[host].doubts
        level = firm or hosted or self._known(max(self._marks_of(group)[0]))
        sure = self._sure_slopes(group, labels)
        total = sum(self.planes[index].shape.area for index in group)
        weak = 0.0
        for linked, _ in self.pitched:
            members = set(linked) & set(group)
            if not members & sure:
                weak = max(weak, sum(self.planes[index].shape.area for index in members))
        return frozenset([*(["level"] if not level else []), *(["pitch"] if weak >= _SCRAP * total else [])])

    def _sure_slopes(self, group: Sequence[int], labels: Sequence[Label]) -> set[int]:
        """Các mặt của cụm có độ dốc được xác nhận: hai chữ cùng ghi (`_agreeing`), hay nóc và mép cùng khớp hai cốt;
        thêm mặt đối lưng qua nóc với một mặt như thế mà hai mép ngang nhau."""
        heights = [label.z for label in labels] + list(self.marks.levels)
        ridges, eaves = (dict(zip(group, side, strict=True)) for side in self._marks_of(group))
        own = {index for linked, noted in self.pitched if noted for index in linked}
        sure = {
            index
            for index in group
            if (index in own and self._agreeing(index) > 1)
            or all(any(abs(z - end) <= _SPAN_TOL for z in heights) for end in (ridges[index], eaves[index]))
        }
        for edge in self.ridges:
            pair = {edge.i, edge.j}
            if pair & sure and pair <= eaves.keys() and abs(eaves[edge.i] - eaves[edge.j]) <= _LEVEL_TOL:
                sure |= pair
        return sure

    def _valley_lift(self, group: Sequence[int]) -> tuple[float, int] | None:
        """`(độ dời, mặt đã có cốt)` của cụm không có cốt mà cùng đổ nước vào một máng với mặt đã có cốt:
        hai mặt gặp nhau ở máng."""
        for edge in self.valleys:
            for here, there in ((edge.i, edge.j), (edge.j, edge.i)):
                host, plane = self.planes[there], self.planes[here]
                if here in group and host.level:
                    foot, high = _extent(host)[1], _extent(plane)[1]
                    return (host.top - host.tan * foot) - (plane.top - plane.tan * high), there
        return None

    def _mirror_lift(self, group: Sequence[int]) -> tuple[float, int] | None:
        """`(độ dời, mặt đã có cốt)` của cụm không có cốt mà là bản sao của cụm đã có cốt (nhà đối xứng:
        hai cánh, hai mái hiên): cùng bề ngang từng mặt, cùng độ dốc, cùng các hướng nước."""

        def key(members: Sequence[int]) -> list[tuple[bool, float, float]]:
            """Hình dạng của cụm, không kể đặt ở đâu và quay về phía nào của trục."""
            faces = [(self.planes[k], *_extent(self.planes[k])) for k in members]
            return sorted((p.down[0] != 0, p.tan, high - low) for p, low, high in faces)

        mine = key(group)
        numbers = {plane.group for plane in self.planes if plane.level}
        for number in sorted(numbers):
            twin = [k for k, plane in enumerate(self.planes) if plane.group == number]
            other = key(twin)
            if len(other) == len(mine) and all(
                a[0] == b[0] and abs(a[1] - b[1]) <= _TAN_TOL * a[1] and abs(a[2] - b[2]) <= _SAME_LINE
                for a, b in zip(mine, other, strict=True)
            ):
                return max(self._marks_of(twin)[0]) - max(self._marks_of(group)[0]), twin[0]
        return None

    def _twin_lift(self, group: Sequence[int]) -> tuple[float, int] | None:
        """`(độ dời, mặt đã có cốt)` của cụm không có cốt: một mặt của nó là phần tiếp của mặt đã có cốt, bị khối khác
        che khúc giữa, hay nằm sát cạnh mặt ấy với cùng mép trên, mép dưới."""
        for first, second in (*self.twins, *self.abreast):
            for here, there in ((first, second), (second, first)):
                host, plane = self.planes[there], self.planes[here]
                if here in group and host.level and abs(host.tan - plane.tan) <= _TAN_TOL * host.tan:
                    return host.top - plane.top, there
        return None

    def _dormer_lift(self, group: Sequence[int]) -> tuple[float, int] | None:
        """`(độ dời, mặt đã có cốt)` của cụm không có cốt mà cắt vào sườn Mansard: mái cửa đầu hồi, mép ngang
        mép sườn ấy."""
        members = [self.planes[k] for k in group]
        for index, host in enumerate(self.planes):
            if host.level and host.tan > _STEEP and any(host.shape.distance(m.shape) < _SAME_LINE for m in members):
                low = min(m.top - m.tan * _extent(m)[1] for m in members)
                return host.top - host.tan * _extent(host)[1] - low, index
        return None

    def _votes_of(self, group: Sequence[int]) -> list[tuple[float, float, int]]:
        """Phiếu `(độ dời, trọng số, cốt)` của các cốt chưa dùng gần cụm: mỗi cặp (cốt, mép hay nóc của một mặt) một
        phiếu, càng gần đường mép hay đường nóc mà nó chỉ vào càng nặng."""
        votes: list[tuple[float, float, int]] = []
        for number, label in enumerate(self.labels):
            for index in group:
                plane = self.planes[index]
                gap = plane.shape.distance(Point(label.at))
                low, high = _extent(self.planes[index])
                if label.role == "cap" and plane.tan > _STEEP and gap < _CAP_REACH:
                    votes.append((label.z - (plane.top - plane.tan * low), 0.5, number))
                if gap > _NEAR or self.used[number]:
                    continue
                weight = label.reads / (1 + gap / 1000) * (1.0 if self.owner[number] in (None, *group) else _FOREIGN)
                for role, run in (("eave", high), ("ridge", low)):
                    if label.role in (role, None):  # không rõ vai: sát nóc hơn là cốt nóc, sát mép hơn là cốt mép
                        aim = (1.0 if label.role else 0.5) / (1 + abs(_dot(label.at, plane.down) - run) / 1000)
                        votes.append((label.z - (plane.top - plane.tan * run), weight * aim, number))
        return votes

    def _anchor(self, group: Sequence[int]) -> tuple[float, float] | None:
        """`(điểm, độ dời)` đưa cụm về cốt thật theo phiếu nhiều nhất; không cốt nào gần → `None`."""
        votes = self._votes_of(group)

        def score(base: float) -> float:
            """Tổng phiếu của một độ dời (mỗi cốt một phiếu mạnh nhất) nhân số cốt khớp: hai cốt khớp nhau chắc hơn hẳn
            một cốt gần. Cốt lệch đúng số mét chẵn là cốt OCR đọc sai hay mất chữ số hàng mét: tính một phần."""
            best: dict[int, float] = {}
            for value, weight, number in votes:
                off = abs(value - base)
                if off <= _LEVEL_TOL:
                    best[number] = max(best.get(number, 0.0), weight * (1 - off / _LEVEL_TOL / 2))
                elif abs(off - 1000 * round(off / 1000)) <= _DIGIT_TOL:
                    best[number] = max(best.get(number, 0.0), weight * _MISREAD)
            return len(best) * sum(best.values())

        return max(((score(vote[0]), vote[0]) for vote in votes), default=None)

    def _take(self, group: Sequence[int], base: float) -> list[Label]:
        """Các cốt đã neo cụm ở `base`; chúng không bỏ phiếu cho cụm khác nữa."""
        numbers = {number for value, _, number in self._votes_of(group) if abs(value - base) <= _LEVEL_TOL}
        self.used.update(numbers)
        return [self.labels[number] for number in numbers]


def roof_planes(
    faces: Sequence[Face], texts: Sequence[RoofText], mm: float, marks: HouseMarks = NO_MARKS
) -> tuple[list[Plane], list[Edge]]:
    """Mặt mái có hướng, dốc, cao độ (mm tờ: px x `mm`) và các cạnh giữa chúng; ô không phải mặt dốc bị bỏ.

    Cạnh giáp một ô bị bỏ thành cạnh giáp ngoài (`j = -1`). Mặt trong cụm không neo được vào cốt nào có `level = False`:
    `top` khi ấy chỉ đúng tương đối trong cụm.
    """
    if not faces:
        return [], []
    raw = [edge for edge in _edges(faces) if edge.length >= _SIGN_EDGE or not edge.diagonal]
    downs = _directions(faces, raw, texts)
    order = {index: k for k, index in enumerate(sorted(downs, key=lambda k: -faces[k].polygon.area))}

    def scaled(point: XY) -> XY:
        """px → mm."""
        return point[0] * mm, point[1] * mm

    def renumber(edge: Edge) -> Edge | None:
        """Cạnh theo số thứ tự mặt dốc, mm; `None` khi không giáp mặt dốc nào."""
        i, j = order.get(edge.i, -1), order.get(edge.j, -1)
        normal = edge.normal
        if i < 0:
            i, j, normal = j, i, (-normal[0], -normal[1])
        return None if i < 0 else Edge(i, j, scaled(edge.a), scaled(edge.b), normal)

    planes = [
        Plane(_scale(faces[index].polygon, mm), downs[index], marked=faces[index].arrow is not None) for index in order
    ]
    edges = [edge for item in raw if (edge := renumber(item)) is not None]
    solver = _Solver(planes, [edge for edge in edges if edge.j >= 0], texts, mm, marks)
    missing = solver.slopes()
    solver.heights(missing)
    return planes, edges


def _scale(cell: Polygon, mm: float) -> Polygon:
    """Ô px → mm."""
    return Polygon(np.asarray(cell.exterior.coords) * mm, [np.asarray(ring.coords) * mm for ring in cell.interiors])
