"""Mặt mái đọc trên ảnh tờ "MẶT BẰNG MÁI" (MAI-01): nét đậm khép thành ô, mỗi ô một mặt dốc kèm hướng nước chảy.

Tờ mái phân cấp bằng **lượng mực** của nét: nóc, hip, khe, mép mái đậm; tường khuất đứt nét mảnh hơn; gạch lợp và khung
ghi chú mảnh nhất. Ảnh độ sẫm được làm mờ một nhịp (`_SIGMA`), khi đó đáp ứng ở tim nét tỉ lệ với bề dày x độ sẫm, không
phụ thuộc hướng nét, nên một ngưỡng (`_STRONG`) tách được nét mái ở mọi góc. Các bước:

1. `_lines`: đoạn LSD trên ảnh nét đậm → đường thẳng tim nét → các quãng có mực trên đường đó (khe nét chấm gạch được
   nối, quãng bị khung mảnh hay trục màu đè lên được giữ nhờ ngưỡng yếu `_WEAK`).
2. `_polygons`: các quãng cắt nhau thành đồ thị phẳng, mỗi vòng kín là một ô; nét cụt tự rụng.
3. `_hatch_axis` (gạch lợp chạy theo chiều dốc) và `arrows` (mũi tên chỉ hướng nước) cho hướng từng ô.

Không có mô hình học nào: đo trên 12 căn và nửa dev của 21 bộ `anh*`, nét mái tách khỏi nét khuất bằng mực rõ rệt.

shortcut: ảnh phải thẳng trục trang và nét mái đậm hơn nét khuất (bản vẽ CAD in ra); ảnh chụp nghiêng hay tờ mái một bề
dày nét thì trả ít ô hoặc không ô nào, tầng gọi dùng đường mái cũ. Nâng cấp khi có bộ thật như vậy.
"""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from packages.vision.stairs.primitives import lsd

__all__ = ["DOWN", "Face", "TooDenseError", "Vec", "arrows", "darkness", "roof_faces", "solids"]

type Array = NDArray[np.float32]
type Box = tuple[float, float, float, float]
type Vec = tuple[int, int]

DOWN: Final[tuple[Vec, ...]] = ((0, 1), (1, 0), (0, -1), (-1, 0))
"""Bốn hướng nước chảy trên ảnh (x sang phải, y xuống dưới)."""

_SIGMA: Final = 1.5
_STRONG: Final = 0.45
"""Đáp ứng tim nét từ mức này là nét mái: đo trên 23 tờ mái, mép mái 0,50-0,60, nóc/hip 0,60-0,70, nét khuất ≤ 0,40."""
_SOLID: Final = 0.3
"""Nét liền dài hơn `_SOLID_RUN` px chỉ cần mức này: mép mái bị máng xối nền trắng che nửa bề dày còn 0,37. Nét khuất
cùng mức nhưng đứt đoạn 10 px nên không lọt."""
_SOLID_RUN: Final = 40
_WEAK: Final = 0.2
"""Nét mái bị khung mảnh hay trục màu đè còn ≥ mức này; gạch lợp chỉ tới 0,15."""
_MIN_SEG: Final = 12.0
_BRIDGE: Final = (6.0, 60.0)
_LEAN: Final = 8.0
"""Hai đầu hip ở hai bên nóc lệch nhau tới chừng này px."""
_DASH_GAP: Final = 14
"""Số px trống lớn nhất giữa hai quãng đậm của một nét (không kể px còn mực yếu): nét chấm gạch khe mái 8-2-2-2 đơn vị
giấy, chấm nhỏ không tới `_STRONG`."""
_FILLED: Final = 0.3
"""Phần đậm tối thiểu của một quãng nét (nét chấm gạch còn 0,6): quãng chỉ đậm ở hai đầu là chỗ cuống mũi tên vừa xoá
nằm giữa hai mép của một dải mái hẹp."""
_REACH: Final = 5.0
"""Mỗi quãng kéo thêm chừng này px ở hai đầu để chạm nét kia ở góc; phần thừa là nét cụt nên tự rụng."""
_MIN_AREA: Final = 150.0
_HATCH_INK: Final = 0.35
_HATCH_RATIO: Final = 4.0
_HATCH_MIN: Final = 0.015
"""Gạch lợp: gradient trung bình 0,028-0,042 và gấp ≥ 9 lần phương kia; lát nền, trục mảnh, tường khuất đều dưới 0,02
hay đều hai phương (đo 23 tờ mái)."""
_SOLID_INK: Final = 0.6
_HEAD_AREA: Final = 160
_HEAD_SIDE: Final = 20
"""Đầu mũi tên và dấu cốt: đốm đặc còn lại sau khi mòn 5 px, cỡ lớn nhất gặp là 13 px."""
_HEAD_REACH: Final = (12, 34)
"""Quãng (px, tính từ tâm đầu mũi tên) phải là cuống mũi tên."""
_TAIL_MAX: Final = 160
_MAX_STROKES: Final = 6000
"""Trần việc của một tờ (NO-1121): số cặp nét, cặp mặt tăng theo bình phương. Đo cả trang trên 62 lượt đọc tờ mái thật
của 30 căn: nhiều nhất 2.778 nét, 1.152 đầu nét xiên, 531 ô; ba trần đều hơn gấp đôi."""
_MAX_SLANTED_ENDS: Final = 2400
_MAX_CELLS: Final = 1200


class TooDenseError(ValueError):
    """Tờ nhiều nét hay nhiều ô hơn mọi tờ mái thật (trang nhiễu): không đọc khối, tầng gọi dùng đường mái cũ."""

    def __init__(self, **counts: int) -> None:
        """`counts`: các số đếm lúc dừng (`strokes`, `slantedEnds`, `cells`), để tầng gọi ghi log."""
        super().__init__(str(counts))
        self.counts = counts


@dataclass(frozen=True, slots=True)
class Face:
    """Một ô kín của tờ mái (px ảnh trang): đường bao, trục gạch lợp (`"x"`/`"y"`, `None` khi không gạch) và hướng nước
    chảy theo mũi tên (`None` khi ô không có mũi tên)."""

    polygon: Polygon
    hatch: str | None
    arrow: Vec | None


@dataclass(frozen=True, slots=True)
class _Line:
    """Đường thẳng tim nét: véc-tơ chỉ phương `u`, pháp tuyến `n`, khoảng cách `d` tới gốc theo `n`."""

    u: NDArray[np.float64]
    n: NDArray[np.float64]
    d: float

    def at(self, t: NDArray[np.float64], off: NDArray[np.float64] | float = 0.0) -> tuple[Array, Array]:
        """Toạ độ px `(x, y)` của các điểm có vị trí `t` dọc đường, lệch `off` theo pháp tuyến."""
        shift = self.d + off
        return (t * self.u[0] + shift * self.n[0]).astype(np.float32), (t * self.u[1] + shift * self.n[1]).astype(
            np.float32
        )


def _line(theta: float, point: NDArray[np.float64]) -> _Line:
    """Đường qua `point` theo góc `theta` (rad)."""
    u = np.array([math.cos(theta), math.sin(theta)])
    n = np.array([-u[1], u[0]])
    return _Line(u, n, float(point @ n))


def _sample(image: Array, x: Array, y: Array) -> Array:
    """Giá trị ảnh tại toạ độ thực (nội suy); ngoài ảnh là 0. Cột dài được gấp thành nhiều hàng vì `remap` có trần
    cỡ."""
    flat_x, flat_y = x.reshape(1, -1), y.reshape(1, -1)
    parts = [
        cv2.remap(image, flat_x[:, i : i + 30000], flat_y[:, i : i + 30000], cv2.INTER_LINEAR)
        for i in range(0, flat_x.shape[1], 30000)
    ]
    return np.asarray(np.concatenate(parts, axis=1), dtype=np.float32).reshape(x.shape)


def _refine(ink: Array, line: _Line, start: float, stop: float, snapped: bool) -> _Line | None:
    """Kéo đường về đúng tim nét đậm trong `[start, stop]`; `snapped` (nét ngang/dọc) chỉ dời, không xoay.

    `None` khi không đủ điểm đậm dọc quãng (mảnh LSD của chữ).
    """
    off = np.arange(-6.0, 6.01, 0.5)
    for limit in (3.0, 1.5):
        t = np.arange(start, stop)
        values = _sample(ink, *line.at(t[:, None], off[None, :]))
        strong = values.max(axis=1) > _SOLID
        shift = off[values.argmax(axis=1)]
        near = strong & (np.abs(shift - (np.median(shift[strong]) if strong.any() else 0.0)) < limit)
        if near.sum() < 6:
            return None
        if snapped or near.sum() < 20:
            line = _Line(line.u, line.n, line.d + float(shift[near].mean()))
            continue
        slope, base = np.polyfit(t[near], shift[near], 1)
        a, b = (line.u * s + line.n * (line.d + base + slope * s) for s in (start, stop))
        line = _line(math.atan2(b[1] - a[1], b[0] - a[0]), a)
        start, stop = float(a @ line.u), float(b @ line.u)
    return line


def _spans(ink: Array, line: _Line) -> list[tuple[float, float]]:
    """Các quãng `(t0, t1)` có nét đậm trên cả đường: nối khe trống ≤ `_DASH_GAP`, rồi nới theo mực yếu."""
    height, width = ink.shape
    ends = np.array([[0, 0], [width - 1, 0], [0, height - 1], [width - 1, height - 1]]) @ line.u
    t = np.arange(ends.min(), ends.max())
    off = np.array([-1.0, 0.0, 1.0])
    values = _sample(ink, *line.at(t[:, None], off[None, :])).max(axis=1)
    solid = values > _SOLID
    edges = np.flatnonzero(np.diff(np.concatenate(([False], solid, [False])).astype(np.int8)))
    long = [np.arange(a, b) for a, b in edges.reshape(-1, 2).tolist() if b - a >= _SOLID_RUN]
    strong = np.unique(np.concatenate([np.flatnonzero(values > _STRONG), *long]))
    weak = values > _WEAK
    if strong.size < 8:
        return []
    holes = np.concatenate(([0], np.cumsum(~weak)))
    runs: list[list[int]] = [[int(strong[0]), int(strong[0])]]
    for index in strong[1:].tolist():
        last = runs[-1][1]
        if holes[index] - holes[last + 1] <= _DASH_GAP:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    out: list[tuple[float, float]] = []
    for first, last in runs:
        low = int(np.flatnonzero(~weak[: first + 1])[-1]) + 1 if not weak[: first + 1].all() else 0
        gaps = np.flatnonzero(~weak[last:])
        high = last + int(gaps[0]) - 1 if gaps.size else len(t) - 1
        inked = np.count_nonzero((strong >= first) & (strong <= last)) / (last - first + 1)
        if high - low >= _MIN_SEG and inked >= _FILLED:
            out.append((float(t[low]), float(t[high])))
    return out


def _grown(ink: Array, line: _Line, start: float, stop: float, snapped: bool) -> _Line | None:
    """`_refine` rồi, với nét xiên, khớp lại trên cả quãng mực vừa nối được: một mảnh LSD ngắn của nét chấm gạch lệch
    góc nửa độ là đường kéo dài trượt khỏi nét ở đầu kia."""
    refined = _refine(ink, line, start, stop, snapped)
    if refined is None or snapped:
        return refined
    middle = refined.u * ((start + stop) / 2) + refined.n * refined.d
    for _ in range(2):
        at = float(middle @ refined.u)
        whole = next(((a, b) for a, b in _spans(ink, refined) if a - 1 <= at <= b + 1), None)
        if whole is None or whole[1] - whole[0] <= stop - start:
            return refined
        start, stop = whole
        refined = _refine(ink, refined, start, stop, snapped) or refined
    return refined


def _in_text(segments: NDArray[np.float64], texts: Sequence[Box]) -> NDArray[np.bool_]:
    """Đoạn nào nằm lọt trong một hộp chữ (nét của chính chữ đó)."""
    inside = np.zeros(len(segments), dtype=np.bool_)
    for x0, y0, x1, y1 in texts:
        low = (segments[:, [0, 2]] >= x0 - 2).all(axis=1) & (segments[:, [1, 3]] >= y0 - 2).all(axis=1)
        inside |= low & (segments[:, [0, 2]] <= x1 + 2).all(axis=1) & (segments[:, [1, 3]] <= y1 + 2).all(axis=1)
    return inside


def _lines(ink: Array, texts: Sequence[Box]) -> list[LineString]:
    """Mọi quãng nét đậm của ảnh `ink`, mỗi quãng kéo dài `_REACH` ở hai đầu.

    Đoạn dài xét trước và "nuốt" các mảnh cùng đường thẳng, nên mỗi nét chỉ được dò một lần dù LSD chẻ nó thành nhiều
    mảnh hay cho hai mép. Quá `_MAX_STROKES` nét hay `_MAX_SLANTED_ENDS` đầu nét xiên → `TooDenseError`.
    """
    found = lsd((np.clip((ink - 0.25) / 0.4, 0.0, 1.0) * 255).astype(np.uint8))
    size = np.hypot(found[:, 2] - found[:, 0], found[:, 3] - found[:, 1])
    keep = (size >= _MIN_SEG) & ~_in_text(found, texts)
    segments = found[keep][np.argsort(-size[keep], kind="stable")]
    used = np.zeros(len(segments), dtype=np.bool_)
    out: list[LineString] = []
    ends: list[NDArray[np.float64]] = []
    for index, (x0, y0, x1, y1) in enumerate(segments.tolist()):
        if used[index]:
            continue
        used[index] = True
        theta = math.atan2(y1 - y0, x1 - x0)
        square = round(theta / (math.pi / 2)) * math.pi / 2
        snapped = abs(theta - square) < math.radians(2.5)
        line = _line(square if snapped else theta, np.array([(x0 + x1) / 2, (y0 + y1) / 2]))
        ts = segments[index].reshape(2, 2) @ line.u
        refined = _grown(ink, line, float(ts.min()), float(ts.max()), snapped)
        if refined is None:
            continue
        gap = np.abs(segments.reshape(-1, 2, 2) @ refined.n - refined.d)
        used |= (gap < 4.5).all(axis=1)
        for t0, t1 in _spans(ink, refined):
            a, b, *tips = (refined.u * t + refined.n * refined.d for t in (t0 - _REACH, t1 + _REACH, t0, t1))
            out.append(LineString([a, b]))
            ends += [] if snapped else tips
        if len(out) > _MAX_STROKES or len(ends) > _MAX_SLANTED_ENDS:
            raise TooDenseError(strokes=len(out), slantedEnds=len(ends))
    return [*out, *_bridges(ink, ends)]


def _bridges(ink: Array, ends: Sequence[NDArray[np.float64]]) -> list[LineString]:
    """Nóc ngắn thẳng trục nối đầu hai nét hip: nóc của mái bốn dốc gần vuông chỉ dài vài px, LSD không thấy mà thiếu nó
    thì hai mặt đối nhau dính làm một. Đầu hip hay lố qua nóc vài px nên nóc được tìm quanh đoạn nối."""
    out: list[LineString] = []
    for a, b in combinations(ends, 2):
        way = int(np.argmax(np.abs(b - a)))
        length = abs(float(b[way] - a[way]))
        if not _BRIDGE[0] <= length <= _BRIDGE[1] or abs(b[1 - way] - a[1 - way]) > _LEAN:
            continue
        along = np.linspace(min(a[way], b[way]), max(a[way], b[way]), 2 * int(length))
        across = (a[1 - way] + b[1 - way]) / 2 + np.arange(-_REACH, _REACH + 1)
        grid = np.meshgrid(along, across)[:: 1 if way == 0 else -1]
        rows = _sample(ink, grid[0].astype(np.float32), grid[1].astype(np.float32)).min(axis=1)
        if float(rows.max()) > _STRONG:
            at = float(across[int(rows.argmax())])
            tips = [(along[0] - 2 * _REACH, at), (along[-1] + 2 * _REACH, at)]
            out.append(LineString([tip[:: 1 if way == 0 else -1] for tip in tips]))
    return out


def _polygons(lines: Sequence[LineString]) -> list[Polygon]:
    """Các ô kín do nét tạo ra, bỏ ô vụn (< `_MIN_AREA`, hay hẹp hơn vài px: khe giữa hai nét trùng)."""
    return [
        cell
        for cell in polygonize(unary_union(list(lines)))
        if cell.area >= _MIN_AREA and not cell.buffer(-2.5).is_empty
    ]


def _hatch_axis(dark: Array, mask: NDArray[np.uint8]) -> str | None:
    """Trục của gạch lợp trong ô `mask`: năng lượng gradient ngang trội là gạch dọc (`"y"`), dọc trội là gạch ngang
    (`"x"`). Bỏ quanh nét sẫm (chữ, nét khuất, mũi tên); ô không gạch → `None`."""
    ink = cv2.dilate((dark > _HATCH_INK).astype(np.uint8), np.ones((5, 5), np.uint8))
    area = np.where(ink > 0, 0, cv2.erode(mask, np.ones((7, 7), np.uint8))).astype(np.uint8)
    area[:1], area[-1:], area[:, :1], area[:, -1:] = 0, 0, 0, 0
    if int(area.sum()) < 60:
        return None
    ys, xs = np.nonzero(area)
    across = float(np.abs(dark[ys, xs + 1] - dark[ys, xs - 1]).mean())
    along = float(np.abs(dark[ys + 1, xs] - dark[ys - 1, xs]).mean())
    if max(across, along) < _HATCH_MIN or max(across, along) < _HATCH_RATIO * min(across, along):
        return None
    return "y" if across > along else "x"


def darkness(rgb: NDArray[np.uint8]) -> Array:
    """Độ sẫm 0..1 theo kênh sáng nhất: nét màu (trục đỏ, kích thước xanh) chỉ còn sẫm nhẹ, nét đen đè dưới nó vẫn
    đen."""
    return np.asarray(1.0 - rgb.max(axis=2).astype(np.float32) / 255.0, dtype=np.float32)


def solids(rgb: NDArray[np.uint8]) -> list[tuple[float, float]]:
    """Tâm mọi đốm đặc nhỏ (đầu mũi tên, tam giác dấu cốt); trục màu vẽ đè lên đốm không chẻ đôi nó."""
    ink = 1.0 - rgb.min(axis=2).astype(np.float32) / 255.0
    solid = cv2.erode((ink > _SOLID_INK).astype(np.uint8), np.ones((5, 5), np.uint8))
    _, _, stats, centres = cv2.connectedComponentsWithStats(solid)
    sides = stats[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT]].max(axis=1)
    small = (stats[:, cv2.CC_STAT_AREA] <= _HEAD_AREA) & (sides <= _HEAD_SIDE)
    return [(float(x), float(y)) for x, y in centres[1:][small[1:]]]


def arrows(rgb: NDArray[np.uint8]) -> Iterator[tuple[tuple[float, float], Vec]]:
    """`(tâm đầu mũi tên, hướng chỉ)` của mọi mũi tên thẳng trục: đốm đặc nhỏ có một cuống mảnh ở đúng một phía.

    Dấu cốt cao độ cũng là tam giác đặc nhưng không có cuống nên bị loại. Mũi tên nằm trùng một trục màu thì cuống bị
    trục đè (và trục đi tiếp trước mũi): cuống được xét trên mọi màu mực, và đầu phải thuôn về phía chỉ.
    """
    dark, ink = darkness(rgb), 1.0 - rgb.min(axis=2).astype(np.float32) / 255.0
    reach = np.arange(*_HEAD_REACH, dtype=np.float32)
    for head in solids(rgb):
        tails = [vec for vec in DOWN if _is_tail(dark, head, (-vec[0], -vec[1]), reach)]
        if not tails:
            tails = [vec for vec in DOWN if _is_tail(ink, head, (-vec[0], -vec[1]), reach) and _tapers(ink, head, vec)]
        if len(tails) == 1:
            yield head, tails[0]


def _tapers(ink: Array, head: tuple[float, float], way: Vec) -> bool:
    """Đốm ở `head` là tam giác có mũi theo `way`: từ đáy (chỗ rộng nhất) đi tới 4 px vẫn còn rộng, đi lui chỉ còn
    cuống."""
    step, off = np.arange(-12.0, 13.0), np.arange(-9.0, 10.0)
    x = head[0] + step[:, None] * way[0] + off[None, :] * way[1]
    y = head[1] + step[:, None] * way[1] + off[None, :] * way[0]
    solid = _sample(ink, x.astype(np.float32), y.astype(np.float32)) > _SOLID_INK
    left, right = (np.cumprod(half, axis=1).sum(axis=1) for half in (solid[:, 9::-1], solid[:, 9:]))
    width = left + right - solid[:, 9]
    base = int(np.argmax(width))
    return 4 <= base < len(step) - 4 and bool(width[base + 4] >= 5 and width[base - 4] <= 4)


def _is_tail(dark: Array, head: tuple[float, float], way: Vec, reach: Array) -> bool:
    """Từ `head` đi theo `way` có một nét liền mảnh (hai bên trống) suốt quãng `reach`."""
    side = np.arange(-1, 2, dtype=np.float32)
    along = [head[k] + reach * way[k] for k in (0, 1)]
    core = np.max([_sample(dark, along[0] + s * way[1], along[1] + s * way[0]) for s in side], axis=0)
    flank = np.min([_sample(dark, along[0] + s * way[1], along[1] + s * way[0]) for s in (-5.0, 5.0)], axis=0)
    return bool((core > 0.4).mean() > 0.9 and (flank < 0.4).mean() > 0.8)


def _ink(dark: Array, heads: Sequence[tuple[tuple[float, float], Vec]]) -> Array:
    """Ảnh mực nét (đã làm mờ) không còn các mũi tên: cuống mũi tên chạm nóc và mép mái sẽ chẻ đôi mặt mái.

    Chỗ xoá để mức mực yếu (trên `_WEAK`, dưới `_SOLID`): không thành nét, nhưng nét mái bị mũi tên đè vẫn được nối qua.
    Cuống dài quá `_TAIL_MAX` là mũi tên nằm trùng một nét mái, giữ nguyên.
    """
    clean = dark.copy()
    gone = np.zeros(dark.shape, dtype=np.bool_)
    for (x, y), (dx, dy) in heads:
        steps = np.arange(8, _TAIL_MAX + 8, dtype=np.float32)
        on = _sample(dark, x - steps * dx, y - steps * dy) > _HATCH_INK
        length = 0 if on.all() else int(steps[np.flatnonzero(~on)[0]])
        parts = [(-8, 9, 7), (-length, 0, 3)] if length else []
        for first, last, half in parts:
            xs, ys = sorted((x + first * dx, x + last * dx)), sorted((y + first * dy, y + last * dy))
            wide, tall = (0, half) if dx else (half, 0)
            rows = slice(max(round(ys[0]) - tall, 0), round(ys[1]) + tall + 1)
            gone[rows, max(round(xs[0]) - wide, 0) : round(xs[1]) + wide + 1] = True
    clean[gone] = 0.0
    ink = np.asarray(cv2.GaussianBlur(clean, (0, 0), _SIGMA), dtype=np.float32)
    return np.where(gone, np.maximum(ink, 0.22), ink).astype(np.float32)


def roof_faces(rgb: NDArray[np.uint8], texts: Sequence[Box]) -> list[Face]:
    """Các ô kín của hình mái trên ảnh `rgb` (đã cắt theo khung hình); `texts` là hộp chữ OCR cùng hệ px.

    Toạ độ trả về theo px của `rgb`. Mọi ngưỡng px đo ở trang A3 200 dpi: `sheet` co ảnh về cỡ đó
    trước. Tờ quá dày nét hay quá nhiều ô → `TooDenseError`.
    """
    dark = darkness(rgb)
    heads = list(arrows(rgb))
    lines = _lines(_ink(dark, heads), texts)
    cells = _polygons(lines)
    if len(cells) > _MAX_CELLS:
        raise TooDenseError(strokes=len(lines), cells=len(cells))
    faces: list[Face] = []
    for cell in cells:
        x0, y0, x1, y1 = (int(v) for v in cell.bounds)
        x0, y0 = max(x0, 0), max(y0, 0)
        mask = np.zeros((min(y1 + 2, dark.shape[0]) - y0, min(x1 + 2, dark.shape[1]) - x0), dtype=np.uint8)
        rings = [cell.exterior, *cell.interiors]
        cv2.fillPoly(mask, [np.round(np.asarray(r.coords) - (x0, y0)).astype(np.int32) for r in rings], (1,))
        inside = {vec for (x, y), vec in heads if _covers(mask, x - x0, y - y0)}
        hatch = _hatch_axis(dark[y0 : y0 + mask.shape[0], x0 : x0 + mask.shape[1]], mask)
        faces.append(Face(cell, hatch, inside.pop() if len(inside) == 1 else None))
    return faces


def _covers(mask: NDArray[np.uint8], x: float, y: float) -> bool:
    """Điểm `(x, y)` (hệ của `mask`) nằm trong ô."""
    row, col = round(y), round(x)
    return 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1] and bool(mask[row, col])
