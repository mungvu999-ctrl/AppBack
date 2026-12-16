"""Loại mẫu lặp mà `find_stairs` nhầm là thang; nối vế bị tách (NHA-55, port `stairs_filters.py`, việc s4-filter).

Mọi phép thử chạy trên vùng cắt quanh ô (hộp nở thêm nửa kích thước mỗi phía), nét LSD nối theo hướng.
Phủ định (một cái là `keep=False`, điểm ≤ 0,25): grid (họ nét vuông góc đều bước 0,8/1/1,25 lần bước bậc), continues
(≥ 3 nét đều bước vượt cả hai đầu), hatch (bước < 150 mm, > 40 nét, hoặc chéo mọi nét dài ≥ 1,5 m), table (chữ ở
≥ 40 % hàng, cần OCR), wide (bậc > 1,8 m, một vế). Khẳng định (+0,1 mỗi cái): chiếu nghỉ, hai vế, mũi tên/đường gãy,
số bậc liên tiếp, tường dọc cạnh dài.

Đo (dev + test cũ): grid và hatch bỏ đúng nhiều nhất; continues và grid trên bậc rẽ quạt làm mất thang thật — vì thế
`cores` bỏ qua continues/wide. "arrow along run" bật cả trên phát hiện sai: bằng chứng yếu.
"""

import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

import numpy as np
from numpy.typing import NDArray

from packages.vision.stairs.primitives import (
    Array,
    angle_gap,
    as_gray,
    check_scale,
    frame,
    join_family,
    lsd,
    merge_pairs,
    tread_kind,
    with_length_angle,
)
from packages.vision.stairs.types import Box, StairCheck, Stairwell, TextBox

ANG_TOL_DEG: Final = 5.0
"""Lệch hướng tối đa để một nét thuộc họ nét bậc / họ vuông góc, và để hai ô được nối."""
PIECE_MM: Final = 60.0
"""Mảnh LSD ngắn nhất trong vùng cắt."""
HATCH_PITCH_MM: Final = 150.0
MANY_LINES: Final = 40
LONG_MM: Final = 1500.0
"""Nét dài (tường) để thử "chéo mọi tường": gạch chéo vật liệu không song song/vuông góc tường nào."""
WIDE_MM: Final = 1800.0
TREAD_IN_MM: Final = 450.0
"""Nét trong hộp ngắn hơn mức này không tính là bậc khi đo bề rộng vế."""
GRID_RATIOS: Final = (0.8, 1.0, 1.25)
"""Gạch lát thường vuông, đôi khi 1:1,25 so với bước bậc."""
LANDING_MM: Final = 900.0
WALL_STRIP_MM: Final = 250.0
MERGE_GAP_MM: Final = 1200.0
"""Hai ô cùng hướng, cùng bề rộng nằm nối đuôi cách nhau dưới mức này là một vế bị chiếu nghỉ/mũi tên cắt đôi."""
Mask = NDArray[np.uint8] | NDArray[np.bool_]
"""Mặt nạ tường: khác 0 (hoặc True) là tường."""
_WORD: Final = re.compile(r"[^\W\d_]{2,}")
_NUMBER: Final = re.compile(r"\s*\d{1,2}\s*")


@dataclass(frozen=True, slots=True)
class _Context:
    """Nét của vùng cắt trong khung bậc (u dọc bậc, n dọc đường đi) và phạm vi `t` (dọc bậc), `d` (dọc đường đi)."""

    u: Array
    n: Array
    seg: Array
    tread: Array
    perp: Array
    inside: Array
    t: tuple[float, float]
    d: tuple[float, float]
    pitch_px: float


def filter_stairs(
    gray: NDArray[np.uint8],
    mm_per_px: float,
    dets: Sequence[Stairwell],
    texts: Sequence[TextBox] | None = None,
    walls: Mask | None = None,
) -> list[StairCheck]:
    """Phán quyết giữ/loại, lý do, điểm và bằng chứng cho từng ô (cùng thứ tự `dets`).

    `texts` None = không có OCR (bỏ thử bảng và số bậc). `walls` = mặt nạ tường (khác 0 là tường) cùng kích thước
    ảnh; khác kích thước → ValueError (nhân resize trước khi gọi, ở đây không đoán).
    """
    check_scale(mm_per_px)
    gray = as_gray(gray)
    if walls is not None and walls.shape[:2] != gray.shape:
        raise ValueError(f"mặt nạ tường {walls.shape[:2]} khác kích thước ảnh {gray.shape}")
    return [_check(gray, mm_per_px, det, texts, walls) for det in dets]


def _check(
    gray: NDArray[np.uint8],
    mm: float,
    det: Stairwell,
    texts: Sequence[TextBox] | None,
    walls: Mask | None,
) -> StairCheck:
    """Phán quyết một ô: điểm = 0,6 x điểm dò + 0,1 mỗi bằng chứng (+0,1 khi ≥ 8 bậc); có phủ định thì kẹp 0,25."""
    c = _context(gray, mm, det)
    hatch, table = _neg_hatch(c, det, mm), _neg_table(c, det, texts)
    negs = [r for r in (hatch, table, _neg_grid(c, det), _neg_continue(c), _neg_wide(c, det, mm)) if r]
    two = "two flights" if det.n_flights >= 2 else None
    arrow = _pos_break_arrow(c, det)
    pos_all = (_pos_landing(c, mm, gray), two, arrow, _pos_numbers(c, det, texts), _pos_wall(c, mm, walls))
    pos = [r for r in pos_all if r]
    score = min(1.0, 0.6 * det.score + 0.1 * len(pos) + (0.1 if det.n_treads >= 8 else 0.0))
    if negs:
        score = min(score, 0.25) * (0.5 if len(negs) > 1 else 1.0)
    return StairCheck(det, not negs, "; ".join(negs) or "ok", round(score, 3), tuple(pos))


# ---------------- vùng cắt và họ nét ----------------


def _extent(box: Box, v: Array) -> tuple[float, float]:
    """[min, max] của bốn góc hộp chiếu lên vector đơn vị `v`."""
    x0, y0, x1, y1 = box
    p = np.array([[x0, y0], [x1, y0], [x0, y1], [x1, y1]]) @ v
    return float(p.min()), float(p.max())


def _crop(gray: NDArray[np.uint8], box: Box) -> tuple[NDArray[np.uint8], int, int]:
    """Vùng cắt nở nửa kích thước hộp mỗi phía (kẹp trong ảnh) → (ảnh cắt, lệch x, lệch y)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cx0, cy0 = int(max(0, x0 - w / 2)), int(max(0, y0 - h / 2))
    cx1, cy1 = int(min(gray.shape[1], x1 + w / 2)), int(min(gray.shape[0], y1 + h / 2))
    return gray[cy0:cy1, cx0:cx1], cx0, cy0


def _crop_segments(crop: NDArray[np.uint8], ox: int, oy: int, min_px: float) -> Array:
    """Đoạn LSD của vùng cắt theo toạ độ trang → [x0, y0, x1, y1, len, theta]; vùng < 8 px → rỗng."""
    if crop.size == 0 or min(crop.shape) < 8:
        return np.zeros((0, 6))
    seg = with_length_angle(lsd(crop) + np.array([ox, oy, ox, oy], dtype=np.float64))
    return seg[seg[:, 4] >= min_px]


def _family(seg: Array, theta: float, mm: float) -> Array:
    """Nét đã nối của một hướng (±`ANG_TOL_DEG`) → hàng [d, t0, t1] sắp theo d."""
    sub = seg[angle_gap(seg[:, 5], theta) <= ANG_TOL_DEG]
    if not len(sub):
        return np.zeros((0, 3))
    return join_family(sub, theta, mm)


def _regular(ds: Array, pitch_px: float, tol: float) -> int:
    """Số khe kề nhau trong ±`tol` của bước, sau khi gộp các vị trí sát nhau (< 0,4 bước, nét đôi)."""
    ds = np.sort(ds)
    if len(ds) < 2:
        return 0
    keep = [ds[0]]
    for v in ds[1:]:
        if v - keep[-1] > 0.4 * pitch_px:
            keep.append(v)
    gaps = np.diff(keep)
    return int(np.sum(np.abs(gaps - pitch_px) <= tol * pitch_px))


def _context(gray: NDArray[np.uint8], mm: float, det: Stairwell) -> _Context:
    """Nét quanh ô trong khung bậc; `inside` = nét bậc có offset trong đường đi và dài ≥ `TREAD_IN_MM`."""
    u, n = frame(det.angle_deg)
    crop, ox, oy = _crop(gray, det.box)
    seg = _crop_segments(crop, ox, oy, PIECE_MM / mm)
    tread = _family(seg, det.angle_deg, mm)
    perp = _family(seg, (det.angle_deg + 90) % 180, mm)
    d_ext = _extent(det.box, n)
    keep = (tread[:, 0] >= d_ext[0] - 2) & (tread[:, 0] <= d_ext[1] + 2)
    keep &= (tread[:, 2] - tread[:, 1]) * mm >= TREAD_IN_MM
    return _Context(u, n, seg, tread, perp, tread[keep], _extent(det.box, u), d_ext, det.pitch_mm / mm)


def _perp(c: _Context, angle_deg: float) -> tuple[Array, Array, Array]:
    """Họ vuông góc trong khung bậc: vị trí dọc bậc (t) và [a, b] dọc đường đi (d)."""
    p = c.perp
    up, nq = frame((angle_deg + 90) % 180)
    sgn = float(np.sign(nq @ c.u)) or 1.0
    su = float(np.sign(up @ c.n)) or 1.0
    a, b = p[:, 1] * su, p[:, 2] * su
    return p[:, 0] * sgn, np.minimum(a, b), np.maximum(a, b)


# ---------------- phủ định ----------------


def _neg_grid(c: _Context, det: Stairwell) -> str | None:
    """Họ vuông góc đều bước (gần bước bậc) phủ nửa đường đi, số nét cỡ nửa số bậc mỗi vế → lưới gạch lát."""
    if not len(c.perp):
        return None
    pd, a, b = _perp(c, det.angle_deg)
    (t0, t1), (d0, d1) = c.t, c.d
    cover = (np.minimum(b, d1) - np.maximum(a, d0)) >= 0.5 * (d1 - d0)
    margin = 0.05 * (t1 - t0)
    xs = pd[cover & (pd > t0 + margin) & (pd < t1 - margin)]
    best = max(_regular(xs, c.pitch_px * f, 0.2) for f in GRID_RATIOS)
    need = max(3, int(0.5 * det.n_treads / max(1, det.n_flights)))
    if best >= need:
        return f"grid: {best + 1} perpendicular lines at tread pitch (need {need + 1})"
    return None


def _neg_continue(c: _Context) -> str | None:
    """Họ nét bậc chạy tiếp (đều bước, cùng nhịp) quá đường đi ở cả hai phía → hoa văn sàn."""
    tread = c.tread
    if not len(tread):
        return None
    t0, t1 = c.t
    span = t1 - t0
    ref = min(span, float(np.median(c.inside[:, 2] - c.inside[:, 1]))) if len(c.inside) else span
    ok = (np.minimum(tread[:, 2], t1) - np.maximum(tread[:, 1], t0)) >= 0.6 * ref
    pp = c.pitch_px
    before = tread[ok & (tread[:, 0] < c.d[0] - 0.5 * pp), 0]
    after = tread[ok & (tread[:, 0] > c.d[1] + 0.5 * pp), 0]
    rb = _regular(np.append(before, c.d[0]), pp, 0.2)
    ra = _regular(np.append(after, c.d[1]), pp, 0.2)
    if rb >= 3 and ra >= 3:
        return f"continues: {rb}+{ra} tread lines at pitch beyond both ends"
    return None


def _neg_hatch(c: _Context, det: Stairwell, mm: float) -> str | None:
    """Bước mịn, quá nhiều nét, hoặc chéo mọi nét dài quanh đó (< 10 % độ dài song song/vuông góc) → gạch vật liệu."""
    if det.pitch_mm < HATCH_PITCH_MM:
        return f"hatch: pitch {det.pitch_mm:.0f} mm"
    if det.n_treads > MANY_LINES:
        return f"hatch: {det.n_treads} lines"
    long_ = c.seg[c.seg[:, 4] * mm >= LONG_MM]
    if len(long_) < 2:
        return None
    dev = np.abs(((long_[:, 5] - det.angle_deg) % 90 + 45) % 90 - 45)  # 0 = song song hoặc vuông góc
    w = long_[:, 4]
    if np.sum(w[dev <= 8]) < 0.1 * np.sum(w):
        return f"hatch: oblique to walls (min dev {dev.min():.0f} deg)"
    return None


def _centre(box: Box) -> Array:
    """Tâm hộp."""
    return np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])


def _texts_in(texts: Sequence[TextBox], box: Box) -> list[TextBox]:
    """Chữ có tâm nằm trong hộp (kể cả biên)."""
    out: list[TextBox] = []
    for t in texts:
        cx, cy = _centre(t.box)
        if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
            out.append(t)
    return out


def _neg_table(c: _Context, det: Stairwell, texts: Sequence[TextBox] | None) -> str | None:
    """Phần lớn hàng giữa các nét có chữ (không phải số bậc) → bảng, khung tên."""
    if texts is None:
        return None
    words = [t for t in _texts_in(texts, det.box) if _WORD.search(t.text)]
    if len(words) < 3:
        return None
    rows = {int((_centre(t.box) @ c.n - c.d[0]) // c.pitch_px) for t in words}
    nrows = max(1, det.n_treads - 1)
    if len(rows) >= 0.4 * nrows:
        return f"table: words in {len(rows)}/{nrows} rows"
    return None


def _neg_wide(c: _Context, det: Stairwell, mm: float) -> str | None:
    """Bậc dài hơn 1,8 m mà chỉ một vế (bậc thềm rộng giữa cột cũng rớt ở đây — `cores` bỏ qua lý do này)."""
    if det.n_flights >= 2 or not len(c.inside):
        return None
    tread = float(np.median(c.inside[:, 2] - c.inside[:, 1])) * mm
    if tread > WIDE_MM:
        return f"wide: tread {tread:.0f} mm, one flight"
    return None


# ---------------- khẳng định ----------------


def _strip(c: _Context, ts: tuple[float, float], ds: tuple[float, float]) -> tuple[int, int, int, int]:
    """Hộp px (x0, y0 kẹp ≥ 0; x1, y1 chưa kẹp) bao dải [ts] x [ds] trong khung bậc."""
    pts = np.array([c.u * t + c.n * d for t in ts for d in ds])
    lo, hi = np.maximum(0, pts.min(0).astype(int)), pts.max(0).astype(int)
    return int(lo[0]), int(lo[1]), int(hi[0]), int(hi[1])


def _pos_landing(c: _Context, mm: float, gray: NDArray[np.uint8]) -> str | None:
    """Dải trống (< 2 % mực) bề rộng vế, sâu tới 0,9 m, ngay sau một đầu đường đi; dải chạm mép ảnh không tính."""
    for side in (-1, 1):
        d_end = c.d[1] if side > 0 else c.d[0]
        x0, y0, x1, y1 = _strip(c, c.t, (d_end + side * 0.15 * c.pitch_px, d_end + side * LANDING_MM / mm))
        patch = gray[y0:y1, x0:x1]
        if patch.size >= 100 and x1 < gray.shape[1] and y1 < gray.shape[0] and np.mean(patch < 128) < 0.02:
            return "landing"
    return None


def _pos_break_arrow(c: _Context, det: Stairwell) -> str | None:
    """Nét dài dọc đường đi giữa vế (mũi tên, đường đi) hoặc nét chéo 25-70° trong hộp (đường gãy)."""
    run, span = c.d[1] - c.d[0], c.t[1] - c.t[0]
    if len(c.perp):
        pd, a, b = _perp(c, det.angle_deg)
        mid = (pd > c.t[0] + 0.15 * span) & (pd < c.t[1] - 0.15 * span)
        if np.any(mid & ((np.minimum(b, c.d[1]) - np.maximum(a, c.d[0])) >= 0.6 * run)):
            return "arrow along run"
    x0, y0, x1, y1 = det.box
    s = c.seg
    mid_pt = (s[:, 0:2] + s[:, 2:4]) / 2
    s = s[(mid_pt[:, 0] >= x0) & (mid_pt[:, 0] <= x1) & (mid_pt[:, 1] >= y0) & (mid_pt[:, 1] <= y1)]
    dang = angle_gap(s[:, 5], det.angle_deg)
    if np.any((dang >= 25) & (dang <= 70) & (s[:, 4] >= 0.4 * min(span, run))):
        return "break line"
    return None


def _pos_numbers(c: _Context, det: Stairwell, texts: Sequence[TextBox] | None) -> str | None:
    """≥ 3 số nguyên trong hộp, xếp theo đường đi thì tăng (hoặc giảm) từng 1 ở ≥ 2 chỗ."""
    if texts is None:
        return None
    nums = sorted(
        (float(_centre(t.box) @ c.n), int(t.text)) for t in _texts_in(texts, det.box) if _NUMBER.fullmatch(t.text)
    )
    if len(nums) < 3:
        return None
    v = [k for _, k in nums]
    inc = sum(b - a == 1 for a, b in itertools.pairwise(v))
    dec = sum(a - b == 1 for a, b in itertools.pairwise(v))
    return "step numbers" if max(inc, dec) >= 2 else None


def _pos_wall(c: _Context, mm: float, walls: Mask | None) -> str | None:
    """Mặt nạ tường phủ ≥ 25 % dải 250 mm ngay ngoài một cạnh dài của vế."""
    if walls is None:
        return None
    w = WALL_STRIP_MM / mm
    for t_edge, sgn in ((c.t[0], -1), (c.t[1], 1)):
        x0, y0, x1, y1 = _strip(c, (t_edge, t_edge + sgn * w), c.d)
        patch = walls[y0 : y1 + 1, x0 : x1 + 1]
        if patch.size and np.mean(patch > 0) >= 0.25:
            return "wall along side"
    return None


# ---------------- nối vế thẳng hàng ----------------


def merge_flights(dets: Sequence[Stairwell], mm_per_px: float) -> list[Stairwell]:
    """Nối ô cùng hướng (±5°), bề rộng lệch ≤ 25 %, chồng ngang ≥ 75 %, nằm nối đuôi cách < 1,2 m thành một ô.

    Chạy trước `filter_stairs`: vế dài bị chiếu nghỉ hay mũi tên cắt đôi thì từng nửa có thể < 5 bậc.
    """
    check_scale(mm_per_px)
    return merge_pairs(list(dets), lambda a, b: _mergeable(a, b, mm_per_px), _joined)


def _run_frame(det: Stairwell) -> tuple[tuple[float, float], tuple[float, float]]:
    """Phạm vi hộp dọc bậc (bề rộng vế) và dọc đường đi, trong khung hướng của chính ô."""
    u, n = frame(det.angle_deg)
    return _extent(det.box, u), _extent(det.box, n)


def _mergeable(a: Stairwell, b: Stairwell, mm: float) -> bool:
    """Hai ô là hai nửa của cùng một vế (xem `merge_flights`)."""
    if float(angle_gap(a.angle_deg, b.angle_deg)) > ANG_TOL_DEG:
        return False
    (ta, da), (tb, db) = _run_frame(a), _run_frame(b)
    wa, wb = ta[1] - ta[0], tb[1] - tb[0]
    ov = min(ta[1], tb[1]) - max(ta[0], tb[0])
    gap = max(da[0], db[0]) - min(da[1], db[1])
    return min(wa, wb) >= 0.75 * max(wa, wb) and ov >= 0.75 * min(wa, wb) and gap * mm < MERGE_GAP_MM


def _joined(a: Stairwell, b: Stairwell) -> Stairwell:
    """Ô nối: hộp bao, cộng bậc, điểm và số vế lấy lớn hơn, bước/góc của `a`."""
    n = a.n_treads + b.n_treads
    box = (min(a.box[0], b.box[0]), min(a.box[1], b.box[1]), max(a.box[2], b.box[2]), max(a.box[3], b.box[3]))
    return replace(
        a,
        box=box,
        n_treads=n,
        score=max(a.score, b.score),
        n_flights=max(a.n_flights, b.n_flights),
        kind=tread_kind(n),
        merged=a.merged + b.merged,
    )
