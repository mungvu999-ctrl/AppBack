"""Thang cong, xoắn, bậc rẽ quạt từ ảnh bằng hình học (NHA-55, port `stairs_curved.py`, việc s5-curved).

`find_stairs` tìm nét bậc SONG SONG; ở đây nét bậc TOẢ TRÒN: hai bậc kề quay một góc nhỏ gần không đổi và đường kéo
dài của chúng gặp nhau cùng một phía (tâm):
1. Mảnh LSD ≥ 60 mm, mỗi mảnh vào đúng một ô góc 3° (NO-868), nối trong ô (giữ đầu mút thật); nét 500-2500 mm.
2. Hai nét là láng giềng khi trung điểm cách 150-700 mm, quay 2,5-45°, không cắt nhau bên trong, giao điểm X nằm ngoài
   một đầu mỗi nét (loại tâm hoa gió, giao lưới trục), tia từ X tới hai trung điểm cùng chiều (loại dây cung của cung
   cửa), khoảng cách tới X tương tự.
3. Thành phần ≥ 4 nét: RANSAC tâm qua giao điểm từng cặp (tường, tay vịn rớt), làm khớp lại bình phương tối thiểu,
   rms ≤ 0,2 bán kính, bước góc đều, nét quay ≈ bước góc, thử hoa gió.

Hiếm (~4 nhà trong 37); n = 4 phần lớn là nhiễu: dùng n ≥ 5 (dev+test 11/15 thật), n ≥ 8 cho phiếu chắc chắn.
"""

import itertools
import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from packages.vision.stairs.primitives import (
    Array,
    angle_gap,
    as_gray,
    bin_index,
    check_scale,
    groups,
    lsd,
    project,
    with_length_angle,
)
from packages.vision.stairs.types import CurvedKind, CurvedStair

LEN_MM: Final = (500.0, 2500.0)
"""Độ dài nét bậc toả tròn."""
MID_MM: Final = (150.0, 700.0)
"""Khoảng cách trung điểm hai bậc kề."""
TURN_DEG: Final = (2.5, 45.0)
"""Góc quay giữa hai bậc kề, cũng là dải bước góc của quạt."""
MIN_TREADS: Final = 4
PIECE_MM: Final = 60.0
BIN_DEG: Final = 3.0
JOIN_GAP_MM: Final = 120.0
JOIN_TOL_PX: Final = 4.0
"""Lệch pháp tuyến (px, cố định như nhân) để hai mảnh là một nét."""
END_T: Final = 0.12
"""Giao điểm X phải nằm ngoài 12 % hai đầu của mỗi nét (tham số t ≤ 0,12 hoặc ≥ 0,88)."""
RAY_COS: Final = math.cos(math.radians(50.0))
"""Tia từ X tới hai trung điểm lệch < 50°: quạt cùng chiều, dây cung của cung cửa ngược chiều."""
RANSAC_PAIRS: Final = 400
RANSAC_TOL_MM: Final = 60.0
HUB_MM: Final = 120.0


@dataclass(slots=True)
class _Run:
    """Nét đang nối trong một ô góc: offset, đầu cuối t1 và hai đầu mút thật (không phải góc ô)."""

    d: float
    t1: float
    lo: Array
    hi: Array


def find_curved_stairs(gray: NDArray[np.uint8], mm_per_px: float) -> list[CurvedStair]:
    """Mọi quạt bậc toả tròn trên một ảnh render, điểm giảm dần; ảnh hay thước sai → ValueError."""
    check_scale(mm_per_px)
    lines = _candidates(as_gray(gray), mm_per_px)
    comps = groups(len(lines), _neighbours(lines, mm_per_px), MIN_TREADS)
    fans = [f for g in comps if (f := _fan(lines[g], mm_per_px)) is not None]
    return sorted(fans, key=lambda f: -f.score)


def _candidates(gray: NDArray[np.uint8], mm_per_px: float) -> Array:
    """Mảnh LSD ≥ `PIECE_MM` nối theo từng ô góc 3° → [x0, y0, x1, y1] của nét dài `LEN_MM`."""
    seg = with_length_angle(lsd(gray))
    seg = seg[seg[:, 4] >= PIECE_MM / mm_per_px]
    cell = bin_index(seg[:, 5], BIN_DEG)
    out: list[list[float]] = []
    for k in range(round(180.0 / BIN_DEG)):
        out += _join(seg[cell == k, :4], k * BIN_DEG, mm_per_px)
    lines = np.array(out, dtype=np.float64).reshape(-1, 4)
    ln = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1]) * mm_per_px
    return lines[(ln >= LEN_MM[0]) & (ln <= LEN_MM[1])]


def _join(sub: Array, theta: float, mm_per_px: float) -> list[list[float]]:
    """Nối mảnh một ô góc (lệch < 4 px, khe ≤ 120 mm), giữ đầu mút thật.

    Khác `primitives.join_pieces`: không lấy trung bình offset và trả đầu mút thật, vì tâm quạt dựng từ hướng nét
    chính xác — góc ô 3° sẽ làm lệch giao điểm.
    """
    if len(sub) == 0:
        return []
    d, t0, t1 = project(sub, theta)
    r = math.radians(theta)
    u = np.array([math.cos(r), math.sin(r)])
    forward = (sub[:, :2] @ u) <= (sub[:, 2:] @ u)
    keep: list[_Run] = []
    gap = JOIN_GAP_MM / mm_per_px
    for i in np.argsort(t0):
        lo, hi = (sub[i, :2], sub[i, 2:]) if forward[i] else (sub[i, 2:], sub[i, :2])
        if not _extend(keep, float(d[i]), float(t0[i]), float(t1[i]), hi, gap):
            keep.append(_Run(float(d[i]), float(t1[i]), lo, hi))
    return [[*k.lo, *k.hi] for k in keep]


def _extend(keep: list[_Run], d: float, t0: float, t1: float, hi: Array, gap: float) -> bool:
    """Gắn mảnh vào nét đầu tiên thẳng hàng với nó (kéo dài đầu cuối nếu vượt); False khi không nét nào nhận."""
    for k in keep:
        if abs(d - k.d) < JOIN_TOL_PX and t0 - k.t1 <= gap:
            if t1 > k.t1:
                k.t1, k.hi = t1, hi
            return True
    return False


def _cross(p: Array, q: Array, r: Array, s: Array) -> tuple[Array, float, float] | None:
    """Giao của đường p→q và r→s: (điểm, t dọc pq, u dọc rs); song song → None."""
    d1, d2 = q - p, s - r
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-9:
        return None
    w = r - p
    t = (w[0] * d2[1] - w[1] * d2[0]) / den
    u = (w[0] * d1[1] - w[1] * d1[0]) / den
    return p + t * d1, float(t), float(u)


def _neighbours(lines: Array, mm_per_px: float) -> list[tuple[int, int]]:
    """Cạnh (i, j), i < j, giữa hai nét trông như hai bậc toả tròn kề nhau."""
    mids = (lines[:, :2] + lines[:, 2:]) / 2
    th = np.degrees(np.arctan2(lines[:, 3] - lines[:, 1], lines[:, 2] - lines[:, 0])) % 180
    lo, hi = MID_MM[0] / mm_per_px, MID_MM[1] / mm_per_px
    edges: list[tuple[int, int]] = []
    for i in range(len(lines)):
        dm = np.hypot(*(mids - mids[i]).T)
        for j in np.where((dm >= lo) & (dm <= hi))[0]:
            if j > i and _adjacent(lines[i], lines[j], float(angle_gap(th[i], th[j]))):
                edges.append((i, int(j)))
    return edges


def _adjacent(a: Array, b: Array, turn: float) -> bool:
    """Phép thử láng giềng của bước 2 (xem docstring module) cho một cặp nét."""
    if not TURN_DEG[0] <= turn <= TURN_DEG[1]:
        return False
    c = _cross(a[:2], a[2:], b[:2], b[2:])
    # quay ≥ 2,5° với nét ≥ 500 mm thì không bao giờ song song; None gộp vào phép thử "X ngoài đầu nét"
    if c is None or END_T < c[1] < 1 - END_T or END_T < c[2] < 1 - END_T:
        return False
    x = c[0]
    vi, vj = (a[:2] + a[2:]) / 2 - x, (b[:2] + b[2:]) / 2 - x
    if vi @ vj <= RAY_COS * np.linalg.norm(vi) * np.linalg.norm(vj):
        return False
    return _similar_radii(a, b, x) and not _cross_inside(a, b)


def _similar_radii(a: Array, b: Array, x: Array) -> bool:
    """Đầu xa của hai nét cách X tương tự (tỉ lệ 0,6-1,67) và đầu gần lệch ≤ 0,4 đầu xa."""
    ra = np.sort(np.hypot(*(a.reshape(2, 2) - x).T))
    rb = np.sort(np.hypot(*(b.reshape(2, 2) - x).T))
    ratio = (ra[1] + 1) / (rb[1] + 1)
    return bool(0.6 <= ratio <= 1.67 and abs(ra[0] - rb[0]) <= 0.4 * max(ra[1], rb[1]))


def _cross_inside(a: Array, b: Array) -> bool:
    """Hai đoạn cắt nhau bên trong cả hai (chạm ở đầu thì được)."""
    c = _cross(a[:2], a[2:], b[:2], b[2:])
    return c is not None and 0.05 < c[1] < 0.95 and 0.05 < c[2] < 0.95


def _centre_of(s: Array) -> tuple[Array, float]:
    """Điểm gần mọi đường kéo dài nhất (bình phương tối thiểu) và rms khoảng cách (px)."""
    u = (s[:, 2:] - s[:, :2]) / np.linalg.norm(s[:, 2:] - s[:, :2], axis=1, keepdims=True)
    a, b = np.zeros((2, 2)), np.zeros(2)
    for p, v in zip(s[:, :2], u, strict=True):
        m = np.eye(2) - np.outer(v, v)
        a += m
        b += m @ p
    c = np.linalg.lstsq(a, b, rcond=None)[0]
    return c, float(np.sqrt(np.mean(_dist(s, c) ** 2)))


def _dist(s: Array, c: Array) -> Array:
    """Khoảng cách từ điểm c tới từng đường kéo dài."""
    u = (s[:, 2:] - s[:, :2]) / np.linalg.norm(s[:, 2:] - s[:, :2], axis=1, keepdims=True)
    w = c - s[:, :2]
    return np.abs(w[:, 0] * u[:, 1] - w[:, 1] * u[:, 0])


def _inliers(s: Array, mm_per_px: float) -> NDArray[np.bool_]:
    """RANSAC qua giao điểm từng cặp: mặt nạ các nét đi qua tâm chung tốt nhất (tường, tay vịn rớt).

    Hạt giống cố định 0 và ≤ 400 cặp như nhân: kết quả lặp lại được giữa các lần chạy.
    """
    tol = max(3.0, RANSAC_TOL_MM / mm_per_px)
    pairs = list(itertools.combinations(range(len(s)), 2))
    if len(pairs) > RANSAC_PAIRS:
        rng = np.random.default_rng(0)
        pairs = [pairs[k] for k in rng.choice(len(pairs), RANSAC_PAIRS, replace=False)]
    best = np.zeros(len(s), dtype=np.bool_)
    for i, j in pairs:
        c = _cross(s[i, :2], s[i, 2:], s[j, :2], s[j, 2:])
        m = _dist(s, c[0]) <= tol if c is not None else best
        if m.sum() > best.sum():
            best = m
    return best


def _angular_steps(s: Array, c: Array) -> tuple[Array, Array]:
    """Bước góc giữa các bậc quanh tâm (bỏ khe lớn nhất > 60° = phía ngoài quạt) và góc quay của nét kề nhau."""
    m = (s[:, :2] + s[:, 2:]) / 2
    pos = np.degrees(np.arctan2(m[:, 1] - c[1], m[:, 0] - c[0])) % 360
    order = np.argsort(pos)
    ang = pos[order]
    d = (s[:, 2:] - s[:, :2])[order]
    th = np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 180
    steps = np.diff(np.concatenate([ang, ang[:1] + 360]))
    big = int(np.argmax(steps))
    steps_in = np.delete(steps, big) if steps[big] > 60 else steps
    return steps_in, angle_gap(th[1:], th[:-1])


def _fan(comp: Array, mm_per_px: float) -> CurvedStair | None:
    """Kiểm một thành phần: tâm chung, rms nhỏ, bước góc đều, nét quay theo bước, không phải hoa gió."""
    s = comp[_inliers(comp, mm_per_px)]
    if len(s) < MIN_TREADS:
        return None
    c, rms = _centre_of(s)
    r0, r1 = np.hypot(*(s[:, :2] - c).T), np.hypot(*(s[:, 2:] - c).T)
    rin, rout = np.minimum(r0, r1), np.maximum(r0, r1)
    rmid = float(np.median((rin + rout) / 2))
    if rms > 0.2 * rmid:
        return None
    steps_in, turns = _angular_steps(s, c)
    step = float(np.median(steps_in))
    # nét song song nhìn từ tâm rất xa có bước góc nhỏ nhưng gần như không quay
    if not TURN_DEG[0] <= step <= TURN_DEG[1] or not 0.5 * step <= float(np.median(turns)) <= 1.5 * step:
        return None
    reg = float(np.mean(np.abs(steps_in - step) <= 0.5 * step))
    if reg < 0.6 or _through(s, c, rin, rout, mm_per_px) >= 0.5:
        return None
    n = len(s)
    pts = np.vstack([s[:, :2], s[:, 2:]])
    lo, hi = pts.min(0), pts.max(0)
    return CurvedStair(
        box=(float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])),
        centre=(float(c[0]), float(c[1])),
        n_treads=n,
        step_deg=round(step, 1),
        r_inner_mm=round(float(np.median(rin)) * mm_per_px),
        r_outer_mm=round(float(np.median(rout)) * mm_per_px),
        kind=_kind(float(np.sum(steps_in)), n),
        score=round(min(1.0, 0.4 + 0.06 * n) * reg * (1 - rms / (0.2 * rmid) * 0.5), 3),
    )


def _kind(span_deg: float, n: int) -> CurvedKind:
    """spiral khi quét ≥ 200°, winder khi ≤ 6 bậc và quét ≤ 110°, còn lại curved."""
    if span_deg >= 200:
        return "spiral"
    return "winder" if n <= 6 and span_deg <= 110 else "curved"


def _through(s: Array, c: Array, rin: Array, rout: Array, mm_per_px: float) -> float:
    """Phần nét bắt đầu tại tâm và có nét đối diện chạy tiếp qua tâm (hoa gió, không phải thang)."""
    m = (s[:, :2] + s[:, 2:]) / 2
    a = np.degrees(np.arctan2(m[:, 1] - c[1], m[:, 0] - c[0]))
    # shortcut: thang xoắn vẽ tới cột giữa < 120 mm bị coi là hoa gió và mất; nới khi có mẫu thang cột nhỏ để đo
    hub = (rin < 0.1 * rout) | (rin * mm_per_px < HUB_MM)
    k = sum(bool(np.any((np.abs((a - a[i]) % 360 - 180) <= 3) & hub)) for i in np.where(hub)[0])
    return k / len(s)
