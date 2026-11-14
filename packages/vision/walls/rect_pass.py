"""Bước chữ nhật trước xương (WALLS-RECT): tường thẳng trục đọc thẳng từ dải mặt nạ.

Xương Zhang-Suen + `distanceTransform` kéo tim ra mép và lấy bề dày sai khi mặt nạ là **khối dày**
(tường dính sàn WC, lô gia, dải cửa sổ): trên 345 trang held-out IoU mặt nạ 0,807 → tường 0,671.
Quét run-length theo hàng/cột gộp các hàng kề có run trùng mép thành chữ nhật, mỗi chữ nhật là một
đoạn tim + bề dày đúng bằng cạnh ngắn → 0,771, không thêm tường mới nên không sinh tường giả.
Bản vẽ xoay (góc trội theo Hough trên mặt nạ) được xoay về trục rồi xoay ngược đầu mút.
Lát cắt mỏng hơn bề dày thật tại chỗ (hình cong, chéo bị xắt theo hàng/cột) không thành tường; phần mặt nạ
chữ nhật không phủ (tường chéo, cong, cụm vụn) trả về cho vector hoá xương.
Gói không nhập `ml_contracts`/`apps.*`, không đọc biến môi trường; kết quả tất định.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.vision.walls.ink_refine import AxisWall, Frame, refine_line
from packages.vision.walls.types import PointPx, WallSegment

MIN_RUN_PX: Final = 12
"""Run ngắn hơn ngần này (px) không góp chữ nhật: nét mảnh hơn thế là chữ/nét kích thước, xương lo."""
_EDGE_TOL_RATIO: Final = 0.10
"""Hai hàng kề cùng một dải khi mép run lệch ≤ max(2 px, ngần này x độ dài run)."""
_EDGE_TOL_PX: Final = 3.0
"""Răng cưa của mặt nạ xoay bằng `INTER_NEAREST` lệch mép tới 3 px giữa hai hàng kề."""
_ASPECT_MIN: Final = 2.0
"""Chữ nhật phải dài ≥ ngần này lần cạnh ngắn; ô vuông là giao của hai lượt quét, bỏ."""
_FILL_MIN: Final = 0.85
"""Chữ nhật phải được mặt nạ tô ≥ ngần này diện tích: dải cong/chéo gộp bbox tô thưa hơn, để cho xương."""
_SLICE_RATIO: Final = 0.7
"""Chữ nhật mỏng hơn ngần này lần bề dày thật tại chỗ là lát cắt ngang của hình cong/chéo, bỏ.

Bề dày thật = 2 x phân vị 80 của distance transform dọc tim chữ nhật: phân vị thay vì max để nút giao với tường
dày hơn (distance lớn ở một đoạn ngắn) không làm vách mảnh bị coi là lát cắt."""
_SLICE_MAX_LEN: Final = 4 * MIN_RUN_PX
"""Chữ nhật dài từ ngần này trở lên không bị coi là lát cắt (cung bán kính tới ~10 bề dày cho dây ≤ 4,5 bề dày).
Dải dài mảnh dọc thân tường lệch trục do `_is_face` bắt (đo run vuông góc, không lẫn với tường dày thẳng hàng)."""
_COVER_DROP: Final = 0.9
"""Chữ nhật đã bị chữ nhật lớn hơn phủ ≥ ngần này diện tích thì bỏ (cùng tường, hai lượt quét)."""
_FUSE_OFFSET_RATIO: Final = 0.2
"""Hai đoạn cùng đường khi tim lệch ≤ max(2 px, ngần này x bề dày)."""
_FUSE_THICK_TOL: Final = 0.4
"""Bề dày lệch tương đối ≤ ngần này mới gộp thẳng hàng."""
_EMPTY_GAP_RATIO: Final = 1.0
"""Khe trống (mặt nạ không tô) dọc trục ≤ ngần này lần bề dày thì gộp (mặt nạ đứt vụn); khe cửa ≥ 600 mm = 2-9 lần
bề dày tường nên không bị bắc cầu. Khe mặt nạ tô kín (tường liền bị tách ở nút, răng cưa) gộp bất kể dài."""
_SLIVER_RATIO: Final = 0.5
"""Dải mỏng hơn ngần này lần dải song song kề mặt nó (mép răng cưa, nhất là sau khi xoay) bị dải kia nuốt."""
_STACK_OVERLAP: Final = 0.8
"""Hai dải song song áp mặt nhau chồng dọc trục ≥ ngần này x dải ngắn: dải mỏng (≤ `_SLIVER_RATIO`) bị nuốt; hai dải
dài gần bằng nhau (≥ ngần này x dải dài) là một tường bị run-length tách đôi theo bề dày, gộp thành một dải."""
_FACE_RATIO: Final = 2.5
"""Dải mà mặt nạ vuông góc qua tim nó dày ≥ ngần này x bề dày dải (trung vị dọc dải), sau khi đã gộp dải áp mặt, là
mảnh mép của một thân không thẳng trục (tường lệch trục vài độ): bỏ, thân đó để xương đọc."""
_FACE_SAMPLES: Final = 16
"""Số cột/hàng lấy mẫu dọc dải khi đo bề dày mặt nạ vuông góc."""
_STACK_GAP_PX: Final = 1.0
"""Hai dải song song coi là áp mặt khi khe giữa hai mặt ≤ ngần này (hàng kề nhau của cùng mặt nạ)."""
_TILT_MIN_DEG: Final = 1.5
"""Góc trội nhỏ hơn ngần này coi như thẳng ảnh, không xoay."""
_TILT_PEAK_DEG: Final = 1.5
"""Nét lệch đỉnh histogram góc ≤ ngần này góp vào trung bình góc trội."""
_SLANT_MIN_DEG: Final = 5.0
"""Đoạn xương lệch ≥ ngần này khỏi cả trục ảnh lẫn trục góc trội là tường xiên: giữ từ xương trên cả mặt nạ."""
_RESIDUAL_PAD_PX: Final = 2
"""Phần mặt nạ cách mép chữ nhật ≤ ngần này không tính là còn lại (răng cưa mép)."""
_RESIDUAL_MIN_SIDE: Final = 2 * MIN_RUN_PX
"""Thành phần còn lại phải có cạnh bao ≥ ngần này mới đưa cho xương; nhỏ hơn là vụn."""
_CONFIDENCE: Final = 0.9
"""Độ tin của đoạn chữ nhật: cạnh ngắn đo trực tiếp, không qua xương (xương cho 0,5-1,0)."""

Axis = Literal["h", "v"]


@dataclass(slots=True)
class _Strip:
    """Một đoạn thẳng trục đang gộp, trong hệ đã xoay: tim `value`, chạy `lo..hi`, bề dày `thick`."""

    axis: Axis
    value: float
    lo: float
    hi: float
    thick: float

    def length(self) -> float:
        """Độ dài dọc trục."""
        return self.hi - self.lo


def _rects(mask: NDArray[np.bool_], axis: Axis) -> list[tuple[int, int, int, int]]:
    """Chữ nhật `(x, y, w, h)` từ run-length theo hàng (`h`) hay cột (`v`, quét trên ma trận chuyển vị).

    Mỗi hàng: run ≥ `MIN_RUN_PX`; run nối vào dải đang mở nếu dải kết thúc ở hàng trước và hai mép lệch
    ≤ dung sai, không thì mở dải mới. Dải mở là danh sách `[lo, hi, hàng đầu, hàng cuối + 1]`.
    """
    grid = mask if axis == "h" else mask.T
    open_: list[list[int]] = []
    done: list[list[int]] = []
    for row_index in range(grid.shape[0]):
        edges = np.diff(np.concatenate(([0], grid[row_index].astype(np.int8), [0])))
        starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
        nxt: list[list[int]] = []
        for lo, hi in zip(starts.tolist(), ends.tolist(), strict=True):
            if hi - lo < MIN_RUN_PX:
                continue
            tol = max(_EDGE_TOL_PX, _EDGE_TOL_RATIO * (hi - lo))
            hit = next(
                (s for s in open_ if s[3] == row_index and abs(s[0] - lo) <= tol and abs(s[1] - hi) <= tol), None
            )
            if hit is None:
                nxt.append([lo, hi, row_index, row_index + 1])
                continue
            hit[0], hit[1], hit[3] = min(hit[0], lo), max(hit[1], hi), row_index + 1
            open_.remove(hit)
            nxt.append(hit)
        done.extend(open_)
        open_ = nxt
    done.extend(open_)
    if axis == "h":
        return [(lo, r0, hi - lo, r1 - r0) for lo, hi, r0, r1 in done]
    return [(r0, lo, r1 - r0, hi - lo) for lo, hi, r0, r1 in done]


def _is_slice(strip: _Strip, dist: NDArray[np.float32]) -> bool:
    """Dải mỏng hơn `_SLICE_RATIO` lần bề dày mặt nạ thật dọc tim nó (2 x phân vị 80 của distance transform).

    Chỉ xét dải ngắn hơn `_SLICE_MAX_LEN`: lát cắt của cung/chéo đều ngắn, còn nét mảnh 1-2 px chạy dài là vách
    thật (bản CAD) — distance transform của nét 1 px là 1 nên không thể so bề dày. Đo sau `_trim_ends`: phần dải nằm
    trong tường vuông góc (nút T, góc) đã bị cắt, không làm bề dày đo được phình lên.
    """
    if strip.length() >= _SLICE_MAX_LEN:
        return False
    lo, hi = math.floor(strip.lo), max(math.floor(strip.lo) + 1, math.ceil(strip.hi))
    centre = min(dist.shape[0 if strip.axis == "h" else 1] - 1, math.floor(strip.value))
    line = dist[centre, lo:hi] if strip.axis == "h" else dist[lo:hi, centre]
    return strip.thick < _SLICE_RATIO * 2.0 * float(np.percentile(line, 80))


def _trim_ends(strips: list[_Strip]) -> None:
    """Đầu dải nằm trong thân dải vuông góc (góc L, nút T) kéo về tim dải đó, như nút của xương.

    Run-length chạy tới mặt ngoài tường vuông góc nên dải dài thêm nửa bề dày ở mỗi góc; nhịp đo giữa hai tường
    (ghép chữ kích thước) sẽ sai nửa bề dày. Dải vuông góc được ghi vào ô lưới theo dải bề dày của nó quanh tim.
    """
    grid: defaultdict[tuple[Axis, int], list[_Strip]] = defaultdict(list)
    for o in strips:
        half = o.thick / 2.0 + _EDGE_TOL_PX
        for cell in _bins(o.value - half, o.value + half):
            grid[(o.axis, cell)].append(o)
    other: dict[Axis, Axis] = {"h": "v", "v": "h"}
    for s in strips:
        for end in ("lo", "hi"):
            at = getattr(s, end)
            hits = [
                o
                for o in grid[(other[s.axis], math.floor(at / _BIN_PX))]
                if o.lo <= s.value <= o.hi and abs(at - o.value) <= o.thick / 2.0 + _EDGE_TOL_PX
            ]
            if hits:
                node = min(hits, key=lambda o: abs(at - o.value)).value
                if node > s.lo if end == "hi" else node < s.hi:
                    setattr(s, end, node)


def _strips(mask: NDArray[np.bool_]) -> list[_Strip]:
    """Chữ nhật hai lượt quét → đoạn thẳng trục: bỏ ô vuông, hình tô thưa, hình đã bị hình lớn hơn phủ; cắt đầu dải
    về tim dải vuông góc rồi mới bỏ lát cắt mỏng."""
    dist = np.asarray(cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5), np.float32)
    rects = [
        r
        for r in _rects(mask, "h") + _rects(mask, "v")
        if max(r[2], r[3]) >= _ASPECT_MIN * min(r[2], r[3])
        and mask[r[1] : r[1] + r[3], r[0] : r[0] + r[2]].mean() >= _FILL_MIN
    ]
    rects.sort(key=lambda r: -r[2] * r[3])
    cover = np.zeros(mask.shape, np.uint8)
    out: list[_Strip] = []
    for x, y, w, h in rects:
        if cover[y : y + h, x : x + w].mean() >= _COVER_DROP:
            continue
        cover[y : y + h, x : x + w] = 1
        if w >= h:
            out.append(_Strip("h", y + h / 2.0, float(x), float(x + w), float(h)))
        else:
            out.append(_Strip("v", x + w / 2.0, float(y), float(y + h), float(w)))
    _trim_ends(out)
    return [s for s in out if not _is_slice(s, dist)]


def _gap_filled(mask: NDArray[np.bool_], one: _Strip, two: _Strip) -> bool:
    """Khe dọc trục giữa hai dải cùng đường được mặt nạ tô ≥ `_FILL_MIN` trên dải bề dày (tường liền, chỉ bị tách)."""
    lo, hi = math.floor(min(one.hi, two.hi)), math.ceil(max(one.lo, two.lo))
    if hi <= lo:
        return True
    half = max(1.0, min(one.thick, two.thick) / 2.0)
    value = (one.value + two.value) / 2.0
    a, b = max(0, math.floor(value - half)), max(1, math.ceil(value + half))
    band = mask[a:b, lo:hi] if one.axis == "h" else mask[lo:hi, a:b]
    return band.size > 0 and float(band.mean()) >= _FILL_MIN


def _mergeable(kept: _Strip, new: _Strip, mask: NDArray[np.bool_]) -> bool:
    """Cùng trục, tim gần, bề dày gần; khe dọc trục ≤ `_EMPTY_GAP_RATIO` bề dày, hay dài hơn nhưng mặt nạ tô kín."""
    thick = max(kept.thick, new.thick)
    if kept.axis != new.axis or abs(kept.value - new.value) > max(_EDGE_TOL_PX, _FUSE_OFFSET_RATIO * thick):
        return False
    if abs(kept.thick - new.thick) / thick > _FUSE_THICK_TOL:
        return False
    gap = max(new.lo - kept.hi, kept.lo - new.hi)
    return gap <= _EMPTY_GAP_RATIO * thick or _gap_filled(mask, kept, new)


_BIN_PX: Final = 16
"""Ô lưới (px) của chỉ mục theo tim/toạ độ: so cặp chỉ trong ô kề, tránh O(n²) khi trang có hàng vạn dải."""


def _bins(low: float, high: float) -> range:
    """Các ô lưới chứa khoảng `[low, high]`."""
    return range(math.floor(low / _BIN_PX), math.floor(high / _BIN_PX) + 1)


def _stack(strips: list[_Strip]) -> list[_Strip]:
    """Dải song song áp mặt nhau (khe ≤ `_STACK_GAP_PX`) và chồng dọc trục ≥ `_STACK_OVERLAP` dải ngắn: dải mỏng
    ≤ `_SLIVER_RATIO` dải kia (răng cưa dọc mặt tường) bị nuốt; hai dải dài gần bằng nhau gộp thành một dải phủ cả hai
    bề dày (một tường bị run-length tách theo bề dày do mép lệch). Lặp tới khi không còn cặp; tra theo ô lưới của tim.
    """
    changed = True
    while changed:
        changed = False
        out: list[_Strip] = []
        index: defaultdict[tuple[str, int], list[_Strip]] = defaultdict(list)
        widest = max((s.thick for s in strips), default=0.0)
        for s in sorted(strips, key=lambda s: (-s.length(), -s.thick)):
            reach = (s.thick + widest) / 2.0 + _STACK_GAP_PX
            hit = None
            for o in (o for k in _bins(s.value - reach, s.value + reach) for o in index[(s.axis, k)]):
                if abs(o.value - s.value) > (o.thick + s.thick) / 2.0 + _STACK_GAP_PX:
                    continue
                if min(o.hi, s.hi) - max(o.lo, s.lo) < _STACK_OVERLAP * s.length():  # s is the shorter one
                    continue
                if s.thick <= _SLIVER_RATIO * o.thick:
                    hit = o
                    break
                if s.length() >= _STACK_OVERLAP * o.length():
                    low = min(o.value - o.thick / 2.0, s.value - s.thick / 2.0)
                    high = max(o.value + o.thick / 2.0, s.value + s.thick / 2.0)
                    o.value, o.thick = (low + high) / 2.0, high - low
                    o.lo, o.hi = min(o.lo, s.lo), max(o.hi, s.hi)
                    hit = o
                    break
            if hit is None:
                out.append(s)
                index[(s.axis, math.floor(s.value / _BIN_PX))].append(s)
            else:
                changed = True
        strips = out
    return strips


def _fuse(strips: list[_Strip], mask: NDArray[np.bool_]) -> list[_Strip]:
    """Gộp lặp các đoạn thẳng hàng (tim, bề dày trung bình trọng số độ dài) tới khi không còn cặp nào.

    Ứng viên gộp tra theo ô lưới của tim (`_BIN_PX` ≥ dung sai tim) nên mỗi dải chỉ so với vài dải lân cận.
    """
    changed = True
    while changed:
        changed = False
        out: list[_Strip] = []
        index: defaultdict[tuple[str, int], list[_Strip]] = defaultdict(list)
        for s in sorted(strips, key=lambda s: (s.axis, s.value, s.lo)):
            cell = math.floor(s.value / _BIN_PX)
            near = (o for k in (cell - 1, cell, cell + 1) for o in index[(s.axis, k)])
            kept = next((o for o in near if _mergeable(o, s, mask)), None)
            if kept is None:
                out.append(s)
                index[(s.axis, cell)].append(s)
                continue
            w0, w1 = kept.length(), s.length()
            kept.value = (kept.value * w0 + s.value * w1) / (w0 + w1)
            kept.thick = (kept.thick * w0 + s.thick * w1) / (w0 + w1)
            kept.lo, kept.hi = min(kept.lo, s.lo), max(kept.hi, s.hi)
            changed = True
        strips = out
    return strips


def _bbox(s: _Strip) -> tuple[float, float, float, float]:
    """Hộp bao `(x0, y0, x1, y1)` của thân dải."""
    half = s.thick / 2.0
    if s.axis == "h":
        return (s.lo, s.value - half, s.hi, s.value + half)
    return (s.value - half, s.lo, s.value + half, s.hi)


def _absorb_slivers(strips: list[_Strip]) -> list[_Strip]:
    """Bỏ dải mỏng ≤ `_SLIVER_RATIO` lần một dải dày hơn mà thân nó nằm trong thân dải kia (nới bề dày + dung sai mép).

    Mép răng cưa (scan, mặt nạ đã xoay) để lại dải 1-3 px áp mặt thân tường, cùng trục hay vuông góc; chúng không
    phải tường riêng. Dải dày đã giữ được ghi vào mọi ô lưới mà hộp bao của nó chạm; dải mỏng chỉ tra ô của mình.
    """
    out: list[_Strip] = []
    grid: defaultdict[tuple[int, int], list[_Strip]] = defaultdict(list)
    for s in sorted(strips, key=lambda s: -s.thick):
        x0, y0, x1, y1 = _bbox(s)
        pad = s.thick + _EDGE_TOL_PX
        cx, cy = math.floor((x0 + x1) / 2.0 / _BIN_PX), math.floor((y0 + y1) / 2.0 / _BIN_PX)
        if any(
            s.thick <= _SLIVER_RATIO * o.thick
            and (h := _bbox(o))[0] - pad <= x0
            and h[1] - pad <= y0
            and x1 <= h[2] + pad
            and y1 <= h[3] + pad
            for o in grid[(cx, cy)]
        ):
            continue
        out.append(s)
        for bx in _bins(x0 - pad, x1 + pad):
            for by in _bins(y0 - pad, y1 + pad):
                grid[(bx, by)].append(s)
    return out


def _dominant_tilt(mask: NDArray[np.bool_]) -> float:
    """Góc trội (độ, -45..45) của nét mặt nạ theo HoughLinesP, trọng số độ dài; không đủ nét → 0.

    Ô histogram 1° chỉ cho đỉnh thô (lệch tới 1,5° với tường 45°: xoay sai ngần ấy thì tường thành dải 1-3 px);
    góc trả về là trung bình trọng số các nét trong ±`_TILT_PEAK_DEG` quanh đỉnh (vòng 90°)."""
    edges = cv2.Canny(mask.astype(np.uint8) * 255, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, 60, minLineLength=40, maxLineGap=4)
    if lines is None:
        return 0.0
    angles, weights = [], []
    for x1, y1, x2, y2 in lines.reshape(-1, 4).tolist():
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 90.0
        angles.append(angle - 90.0 if angle > 45.0 else angle)
        weights.append(math.hypot(x2 - x1, y2 - y1))
    hist, _ = np.histogram(angles, bins=90, range=(-45.0, 45.0), weights=weights)
    peak = -45.0 + hist.argmax() + 0.5
    off = (np.asarray(angles) - peak + 45.0) % 90.0 - 45.0
    near = np.abs(off) <= _TILT_PEAK_DEG
    tilt = peak + float(np.average(off[near], weights=np.asarray(weights)[near]))
    return (tilt + 45.0) % 90.0 - 45.0


def _refine(strips: list[_Strip], gray: NDArray[np.uint8], frame: Frame) -> None:
    """Dời tim từng đường về giữa nét mực và lấy bề dày mực (cùng `refine_line` của bước 8c xương)."""
    lines: defaultdict[tuple[Axis, float], list[_Strip]] = defaultdict(list)
    for s in strips:
        lines[(s.axis, round(s.value, 2))].append(s)
    for members in lines.values():
        fit = refine_line(gray, [AxisWall(m.axis, m.value, m.lo, m.hi, m.thick) for m in members], frame)
        if fit is None:
            continue
        for member, width in zip(members, fit.thicknesses, strict=True):
            member.value = fit.value
            if width is not None:
                member.thick = width


def _to_walls(strips: Sequence[_Strip], back: NDArray[np.float64] | None) -> list[WallSegment]:
    """Đoạn thẳng trục → `WallSegment` toạ độ ảnh gốc; `back` là affine 2x3 xoay ngược (None: không xoay)."""
    walls: list[WallSegment] = []
    for s in strips:
        a, b = ((s.lo, s.value), (s.hi, s.value)) if s.axis == "h" else ((s.value, s.lo), (s.value, s.hi))
        if back is not None:
            a = tuple((back @ np.array([a[0], a[1], 1.0])).tolist())
            b = tuple((back @ np.array([b[0], b[1], 1.0])).tolist())
        start: PointPx = (round(a[0], 2), round(a[1], 2))
        end: PointPx = (round(b[0], 2), round(b[1], 2))
        if end < start:
            start, end = end, start
        walls.append(WallSegment(start, end, round(s.thick, 2), _CONFIDENCE))
    return walls


def _raster(walls: Sequence[WallSegment], shape: tuple[int, int]) -> NDArray[np.bool_]:
    """Thân tường của các đoạn (chữ nhật quanh tim) trên lưới `shape`."""
    out = np.zeros(shape, np.uint8)
    for w in walls:
        a, b = np.array(w.start), np.array(w.end)
        d = b - a
        n = np.array([-d[1], d[0]]) / max(float(np.hypot(*d)), 1e-6) * (w.thickness_px / 2.0)
        poly = np.rint(np.array([a + n, b + n, b - n, a - n]) * 16).astype(np.int32)
        cv2.fillConvexPoly(out, poly, 1, cv2.LINE_8, 4)
    return out.astype(bool)


def _iou(a: NDArray[np.bool_], b: NDArray[np.bool_]) -> float:
    """IoU hai mặt nạ bool (rỗng cả hai → 0)."""
    return float((a & b).sum() / max(1, int((a | b).sum())))


def _is_face(strip: _Strip, mask: NDArray[np.bool_]) -> bool:
    """Trung vị độ dài run mặt nạ vuông góc qua tim dải ≥ `_FACE_RATIO` x bề dày dải (xem `_FACE_RATIO`)."""
    grid = mask if strip.axis == "h" else mask.T  # hàng = toạ độ vuông góc, cột = dọc dải
    centre = min(grid.shape[0] - 1, max(0, math.floor(strip.value)))
    runs = []
    for col in np.linspace(strip.lo, strip.hi - 1, _FACE_SAMPLES).astype(int).tolist():
        line = grid[:, min(grid.shape[1] - 1, max(0, col))]
        if not line[centre]:
            continue
        above, below = np.flatnonzero(~line[:centre]), np.flatnonzero(~line[centre:])
        top = above[-1] + 1 if above.size else 0
        bottom = centre + below[0] if below.size else line.size
        runs.append(bottom - top)
    return bool(runs) and float(np.median(runs)) >= _FACE_RATIO * strip.thick


def _pass(mask: NDArray[np.bool_]) -> list[_Strip]:
    """Một lượt trên mặt nạ đã thẳng trục: chữ nhật → gộp thẳng hàng → nuốt/gộp dải áp mặt → bỏ mảnh mép thân lệch
    trục → gộp thẳng hàng lại."""
    strips = _absorb_slivers(_stack(_fuse(_strips(mask), mask)))
    return _fuse([s for s in strips if not _is_face(s, mask)], mask)


def _inked(strips: list[_Strip], mask: NDArray[np.bool_], gray: NDArray[np.uint8] | None, frame: Frame) -> list[_Strip]:
    """(Tuỳ) tim/bề dày theo mực rồi gộp thẳng hàng lần nữa (tim theo mực có thể đưa hai mảnh về cùng đường)."""
    if gray is None or not strips:
        return strips
    _refine(strips, gray, frame)
    return _fuse(strips, mask)


def _padded(walls: Sequence[WallSegment], shape: tuple[int, int]) -> NDArray[np.bool_]:
    """Thân tường nới `_RESIDUAL_PAD_PX` (răng cưa mép không tính là phần còn lại)."""
    kernel = np.ones((2 * _RESIDUAL_PAD_PX + 1, 2 * _RESIDUAL_PAD_PX + 1), np.uint8)
    return cv2.dilate(_raster(walls, shape).astype(np.uint8), kernel).astype(bool)


def slanted_walls(walls: Sequence[WallSegment], mask: NDArray[np.bool_]) -> tuple[list[WallSegment], NDArray[np.bool_]]:
    """Đoạn xương (vector hoá cả mặt nạ) là tường xiên/cong, kèm thân của chúng nới `_RESIDUAL_PAD_PX`.

    Xiên = lệch ≥ `_SLANT_MIN_DEG` khỏi trục ảnh và khỏi trục góc trội (nếu trang xoay ≥ `_TILT_MIN_DEG`); cong =
    `sagitta_px` ≠ 0. Chỉ nhận đoạn dài ≥ 2 x bề dày và ≥ `MIN_RUN_PX` (mẩu chéo ngắn ở nút là nhiễu của xương).
    Dải chữ nhật không đọc được các tường này (bậc thang, dải 1-3 px dọc thân); xương trên cả mặt nạ đo đúng bề dày,
    còn xương trên phần còn lại thì thiếu ngữ cảnh nút (góc vát thành chữ L).
    """
    tilt = _dominant_tilt(mask)
    frames = (0.0, tilt % 90.0) if abs(tilt) >= _TILT_MIN_DEG else (0.0,)

    def slanted(w: WallSegment) -> bool:
        length = math.dist(w.start, w.end)
        if length < max(MIN_RUN_PX, 2.0 * w.thickness_px):
            return False
        if w.sagitta_px:
            return True
        angle = math.degrees(math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0])) % 90.0
        return all(min(abs(angle - f), 90.0 - abs(angle - f)) >= _SLANT_MIN_DEG for f in frames)

    picked = [w for w in walls if slanted(w)]
    return picked, _padded(picked, mask.shape) if picked else np.zeros(mask.shape, bool)


def rect_walls(
    mask: NDArray[np.bool_], gray: NDArray[np.uint8] | None = None
) -> tuple[list[WallSegment], NDArray[np.bool_]]:
    """Tường thẳng trục từ dải mặt nạ và phần mặt nạ còn lại cho vector hoá xương.

    Thử ở trục ảnh; nếu góc trội ≥ `_TILT_MIN_DEG` thì thử thêm ở hệ đã xoay và giữ kết quả phủ
    mặt nạ tốt hơn (IoU thân tường với mặt nạ). `gray` (ảnh xám `uint8` cùng khổ) → tim/bề dày
    theo nét mực như bước 8c. Phần còn lại = mặt nạ trừ thân tường **theo mặt nạ** (trước khi chỉnh theo mực: bề dày
    mực mỏng hơn mặt nạ sẽ để lại hai dải mép thành tường xương trùng) nới `_RESIDUAL_PAD_PX`, chỉ giữ
    thành phần có cạnh bao ≥ `_RESIDUAL_MIN_SIDE`.
    """
    height, width = mask.shape
    centre = ((width - 1) / 2.0, (height - 1) / 2.0)
    strips, plain = _pass(mask), mask
    walls = _to_walls(strips, None)
    frame, back, page_gray = Frame(0.0, centre), None, gray
    tilt = _dominant_tilt(mask)
    if abs(tilt) >= _TILT_MIN_DEG:
        size = math.ceil(math.hypot(height, width))
        pad_y, pad_x = (size - height) // 2, (size - width) // 2
        big = np.zeros((size, size), np.uint8)
        big[pad_y : pad_y + height, pad_x : pad_x + width] = mask
        pivot = (size / 2.0, size / 2.0)
        turn = cv2.getRotationMatrix2D(pivot, tilt, 1.0)
        rotated = cv2.warpAffine(big, turn, (size, size), flags=cv2.INTER_NEAREST).astype(bool)
        turned_back = np.asarray(cv2.getRotationMatrix2D(pivot, -tilt, 1.0), np.float64)
        turned_back[:, 2] -= (pad_x, pad_y)
        turned = _pass(rotated)
        candidate = _to_walls(turned, turned_back)
        if _iou(_raster(candidate, mask.shape), mask) > _iou(_raster(walls, mask.shape), mask):
            strips, plain, walls, frame, back = turned, rotated, candidate, Frame(0.0, pivot), turned_back
            if gray is not None:
                big_gray = np.full((size, size), 255, np.uint8)
                big_gray[pad_y : pad_y + height, pad_x : pad_x + width] = gray
                page_gray = np.asarray(cv2.warpAffine(big_gray, turn, (size, size), borderValue=255), np.uint8)
    rest = (mask & ~_padded(walls, mask.shape)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    keep = [
        i
        for i in range(1, count)
        if max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) >= _RESIDUAL_MIN_SIDE
    ]
    residual = np.isin(labels, keep) if keep else np.zeros(mask.shape, bool)
    if gray is not None:
        walls = _to_walls(_inked(strips, plain, page_gray, frame), back)
    return walls, residual


_FILL_OPEN_PX: Final = 3
"""Phần mặt nạ tường xương chưa phủ phải dày ≥ ngần này (mở hình thái vuông) mới là khối bị rơi; mỏng hơn là dải mép
do bề dày mực mỏng hơn mặt nạ."""
_FILL_DUP: Final = 0.85
"""Đoạn thêm nằm ≥ ngần này diện tích trong thân tường xương (nới `_RESIDUAL_PAD_PX`) là trùng, bỏ."""
_FILL_BRIDGE: Final = 0.85
"""Đường kéo đầu đoạn thêm tới tim tường xương phải nằm trên mặt nạ ≥ ngần này (không bắc qua khe cửa)."""
_PERP_SIN: Final = 0.5
"""|sin| góc giữa hai đoạn ≥ ngần này (≥ 30°): đầu đoạn thêm kéo tới giao điểm với tim tường kia."""
_PARALLEL_SIN: Final = 0.17
"""|sin| góc ≤ ngần này (≤ 10°): đoạn thêm nối tiếp tường kia, đầu đoạn bắt vào đầu mút gần nhất của nó."""


def _on_mask(mask: NDArray[np.bool_], p: NDArray[np.float64], q: NDArray[np.float64]) -> bool:
    """Đoạn thẳng `p`→`q` nằm trên mặt nạ ≥ `_FILL_BRIDGE` số điểm mẫu (1 px/mẫu)."""
    count = max(2, math.ceil(float(np.hypot(*(q - p)))) + 1)
    xs = np.clip(np.rint(np.linspace(p[0], q[0], count)).astype(int), 0, mask.shape[1] - 1)
    ys = np.clip(np.rint(np.linspace(p[1], q[1], count)).astype(int), 0, mask.shape[0] - 1)
    return float(mask[ys, xs].mean()) >= _FILL_BRIDGE


def _attach(
    seg: WallSegment, walls: Sequence[WallSegment], mask: NDArray[np.bool_]
) -> tuple[WallSegment, tuple[bool, bool]]:
    """Kéo từng đầu đoạn thêm tới tường xương nó chạm; trả đoạn mới và cờ đã nối của hai đầu (theo thứ tự đoạn trả về).

    Tường cắt ngang (≥ 30°): đầu dời dọc trục đoạn tới giao điểm với tim tường kia, nếu giao điểm cách đầu ≤ bề dày
    đoạn + nửa bề dày tường kia + dung sai và nằm trong nhịp tường kia. Tường gần song song (≤ 10°), thẳng hàng: đầu bắt
    vào đầu mút gần nhất của tường kia trong ngần ấy (đầu đã nằm trong nhịp tường kia thì giữ nguyên, coi là nối).
    Đường dời dài hơn `_EDGE_TOL_PX` phải nằm trên mặt nạ; chọn nối dời ít nhất.
    """
    pts = [np.array(seg.start, float), np.array(seg.end, float)]
    length = float(np.hypot(*(pts[1] - pts[0])))
    if length < 1e-6:
        return seg, (False, False)
    u = (pts[1] - pts[0]) / length
    linked = [False, False]
    for k in (0, 1):
        p, best = pts[k], None
        for w in walls:
            a, b = np.array(w.start, float), np.array(w.end, float)
            span = float(np.hypot(*(b - a)))
            if span < 1e-6:
                continue
            v = (b - a) / span
            reach = seg.thickness_px + w.thickness_px / 2.0 + _EDGE_TOL_PX
            cross = u[0] * v[1] - u[1] * v[0]
            if abs(cross) >= _PERP_SIN:
                t = ((a - p)[0] * v[1] - (a - p)[1] * v[0]) / cross
                q = p + t * u
                along = float((q - a) @ v)
                if abs(t) > reach or not -w.thickness_px / 2.0 <= along <= span + w.thickness_px / 2.0:
                    continue
            elif abs(cross) <= _PARALLEL_SIN:
                side = abs((p - a)[0] * v[1] - (p - a)[1] * v[0])
                if side > max(seg.thickness_px, w.thickness_px) / 2.0:
                    continue
                along = float((p - a) @ v)
                q = p if 0.0 <= along <= span else min((a, b), key=lambda e: float(np.hypot(*(e - p))))
                if float(np.hypot(*(q - p))) > reach:
                    continue
            else:
                continue
            move = float(np.hypot(*(q - p)))
            if (best is None or move < best[0]) and (move <= _EDGE_TOL_PX or _on_mask(mask, p, q)):
                best = (move, q)
        if best is not None:
            pts[k] = best[1]
            linked[k] = True
    if float(np.hypot(*(pts[1] - pts[0]))) < MIN_RUN_PX / 2.0:
        return seg, (False, False)
    start: PointPx = (round(float(pts[0][0]), 2), round(float(pts[0][1]), 2))
    end: PointPx = (round(float(pts[1][0]), 2), round(float(pts[1][1]), 2))
    joined = (linked[0], linked[1])
    if end < start:
        start, end = end, start
        joined = (linked[1], linked[0])
    return WallSegment(start, end, seg.thickness_px, seg.confidence), joined


_FREE_PROBE_PX: Final = 3.0
"""Đầu tự do thăm dò xa ngần này (px) ngoài đầu mút: thân tường còn chạy tiếp thì đầu ấy là chỗ cắt, không phải đầu thật."""
_FREE_PROBE_HIT: Final = 0.6
"""Phần mẫu nằm trên mặt nạ ở điểm thăm dò, từ ngần này trở lên coi như thân tường còn chạy tiếp."""


def _end_is_real(mask: NDArray[np.bool_], seg: WallSegment, at_start: bool) -> bool:
    """Đầu tự do của đoạn có phải đầu tường thật không: ngay ngoài nó mặt nạ đã hết (ô cửa, mép bản vẽ).

    Mặt nạ còn đặc ở đó nghĩa là đoạn bị cắt giữa thân tường — lẽ ra phải nối vào tường xương nhưng không nối
    được, giữ lại chỉ thêm một đầu treo. Lấy mẫu ngang bề dày tại điểm cách đầu `_FREE_PROBE_PX`.
    """
    a, b = np.array(seg.start, float), np.array(seg.end, float)
    tip, root = (a, b) if at_start else (b, a)
    span = float(np.hypot(*(tip - root)))
    if span < 1e-6:
        return True
    out = (tip - root) / span
    centre = tip + out * _FREE_PROBE_PX
    side = np.array([-out[1], out[0]])
    offsets = np.linspace(-seg.thickness_px / 2.0, seg.thickness_px / 2.0, max(3, int(seg.thickness_px)))
    pts = centre + side * offsets[:, None]
    xs = np.clip(np.rint(pts[:, 0]).astype(int), 0, mask.shape[1] - 1)
    ys = np.clip(np.rint(pts[:, 1]).astype(int), 0, mask.shape[0] - 1)
    return float(mask[ys, xs].mean()) < _FREE_PROBE_HIT


def fill_walls(
    mask: NDArray[np.bool_],
    gray: NDArray[np.uint8] | None,
    walls: Sequence[WallSegment],
    skeleton: Callable[[NDArray[np.bool_]], Sequence[WallSegment]],
) -> list[WallSegment]:
    """Chế độ bổ sung: đoạn chữ nhật cho phần mặt nạ tường xương (`walls`) làm rơi, đã nối vào đồ thị tường xương.

    Phần chưa phủ = mặt nạ trừ thân `walls` nới `_RESIDUAL_PAD_PX`, mở hình thái `_FILL_OPEN_PX` (bỏ dải mép), giữ
    thành phần có cạnh bao ≥ `MIN_RUN_PX` (khối dày ngắn, đầu tường, trụ, góc). Quét dải trên mặt nạ đầy đủ trong
    hộp bao các thành phần đó nới `MIN_RUN_PX` (khối đọc đủ bề dày cả phần tường xương đã phủ), chỉnh theo mực như
    `rect_walls`. Phần khối không thành dải (hình thang ô cửa sổ, góc vát) đưa cho `skeleton` (vector hoá xương của
    gọi bên ngoài, tránh vòng import). Bỏ đoạn trùng thân tường xương ≥ `_FILL_DUP`; kéo đầu đoạn vào tim tường xương
    (`_attach`) rồi bỏ đoạn không nối được đầu nào, và đoạn chỉ nối một đầu mà đầu còn lại vẫn nằm giữa thân
    mặt nạ (`_end_is_real`) — hai luật này giữ cho chế độ bổ sung không thêm đầu treo mới. Dải chỉ đọc ở trục ảnh.
    """
    covered = _padded(walls, mask.shape)
    left = (mask & ~covered).astype(np.uint8)
    kernel = np.ones((_FILL_OPEN_PX, _FILL_OPEN_PX), np.uint8)
    left = np.asarray(cv2.morphologyEx(left, cv2.MORPH_OPEN, kernel), np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(left, connectivity=8)
    region = np.zeros(mask.shape, bool)
    height, width = mask.shape
    for i in range(1, count):
        x, y, w, h = stats[i, :4].tolist()
        if max(w, h) < MIN_RUN_PX:
            continue
        x0, y0 = max(0, x - MIN_RUN_PX), max(0, y - MIN_RUN_PX)
        x1, y1 = min(width, x + w + MIN_RUN_PX), min(height, y + h + MIN_RUN_PX)
        region[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
    if not region.any():
        return []
    centre = ((width - 1) / 2.0, (height - 1) / 2.0)
    strips = _pass(region)
    boxed = _to_walls(strips, None)
    rest = (left.astype(bool) & ~_padded(boxed, mask.shape)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    keep = [i for i in range(1, count) if max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) >= MIN_RUN_PX]
    loose = list(skeleton(np.isin(labels, keep))) if keep else []
    added: list[WallSegment] = []
    for seg in [*_to_walls(_inked(strips, region, gray, Frame(0.0, centre)), None), *loose]:
        body = _raster([seg], mask.shape)
        if body.sum() == 0 or (body & covered).sum() >= _FILL_DUP * body.sum():
            continue
        joined, ends = _attach(seg, walls, mask)
        if not any(ends):
            continue
        if not all(ends) and not _end_is_real(mask, joined, at_start=not ends[0]):
            continue
        added.append(joined)
    return added
