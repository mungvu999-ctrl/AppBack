"""Thang thẳng từ ảnh render 300 dpi bằng hình học, không mô hình (NHA-55, port `stairs_geom.py`, việc j4-stairs).

Một vế thang trên mặt bằng = dãy nét bậc song song, cách đều 220-330 mm, dài gần bằng nhau (bề rộng vế 550-3000 mm):
1. Đoạn LSD ≥ 80 mm, mỗi đoạn vào đúng một ô góc 4,5° (0° và 90° là tâm ô); trong ô nối mảnh thẳng hàng qua khe
   ≤ 120 mm.
2. Nét cách nhau một bước (200-350 mm) và chồng ≥ 60 % thì liên kết; thành phần ≥ 3 nét, bước trung vị 220-330 mm,
   ≥ 70 % khe trong ±20 % là một vế.
3. Hai vế vuông góc chồng > 50 % hộp nhỏ là lưới gạch lát: bỏ cả hai. Ô thang lớn hơn 4,5 x 9 m bị bỏ (ngói, hoa văn).
4. Vế cách nhau < 700 mm và cùng bước bậc (lệch ≤ 6 %) gộp thành một ô thang: các vế của một thang có bước bằng
   nhau, còn lưới gạch 300 mm của phòng vệ sinh sát thang thì không (STAIR-GOING).

Đo dev của nhân (89 mặt bằng, kind = stair, lưới 4°): P 0,49 / R 0,57 thô theo nhãn, ~0,66 / ~0,93 sau khi xem bằng
mắt; nhầm chính là bảng khung tên, mảng ngói/gạch nhỏ, dải kích thước sát thang; bậc rẽ quạt chỉ thấy phần thẳng.
Lưới 4° của nhân để 90° nằm đúng biên hai ô nên thang dọc bị đếm đôi; đổi sang 4,5° và đo lại ở `changes/NHA-55.md`
(NO-868). Phép thử "lưới cắt ngang" của nhân chưa từng chạy lúc đo, không chuyển (NO-867).
"""

import itertools
import operator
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
    frame,
    groups,
    join_family,
    lsd,
    merge_pairs,
    tread_kind,
    with_length_angle,
)
from packages.vision.stairs.types import Box, Stairwell

PITCH_LINK_MM: Final = (200.0, 350.0)
"""Khoảng cách hai nét bậc kề nhau để được liên kết."""
PITCH_OK_MM: Final = (220.0, 330.0)
"""Bước trung vị của một vế được nhận."""
TREAD_LEN_MM: Final = (550.0, 3000.0)
"""Độ dài nét bậc sau khi nối mảnh = bề rộng vế."""
PIECE_MM: Final = 80.0
"""Mảnh LSD ngắn nhất được giữ: bậc bị mũi tên, tay vịn, số bậc cắt thành mảnh."""
BIN_DEG: Final = 4.5
"""Bề rộng ô góc = 180/40: chia hết 90 nên ngang và dọc đều là tâm ô, mỗi đoạn vào ô gần nhất (NO-868)."""
MIN_LINES: Final = 3
"""Số nét tối thiểu của một vế; 3-4 nét ra "steps"."""
REGULAR_SHARE: Final = 0.7
"""Phần khe phải nằm trong ±20 % bước trung vị."""
TILE_ANGLE_DEG: Final = 60.0
"""Hai vế lệch hướng hơn mức này và chồng hộp > 50 % là lưới gạch lát."""
MERGE_MM: Final = 700.0
"""Vế cách nhau dưới mức này là cùng một ô thang."""
SAME_GOING: Final = 0.06
"""Bước bậc của hai vế cùng một thang lệch nhau tối đa chừng này: bước 270 mm ở 12,7 mm/px là 21 px, trung vị các
khe sai ±0,5 px mỗi vế (±2,4 %). Gạch 300 mm cạnh bậc 270 mm lệch 11 %."""
WELL_MAX_MM: Final = (4500.0, 9000.0)
"""Cạnh ngắn / cạnh dài lớn nhất của ô thang; lớn hơn là hoa văn sàn hay mái."""


@dataclass(frozen=True, slots=True)
class _Flight:
    """Một vế thang trước khi gộp: độ đều bước (`reg`) và hệ số biến thiên độ dài nét (`len_cv`) vào điểm ô thang."""

    box: Box
    n_treads: int
    pitch_mm: float
    angle_deg: float
    reg: float
    len_cv: float


def find_stairs(gray: NDArray[np.uint8], mm_per_px: float) -> list[Stairwell]:
    """Ô thang thẳng trên một ảnh render (uint8 xám hoặc BGR), hộp theo px.

    Ném ValueError khi ảnh không phải uint8 2D/3 kênh hoặc `mm_per_px` không dương. Kết quả gồm cả "steps";
    tầng sau chỉ dùng `kind == "stair"`.
    """
    check_scale(mm_per_px)
    flights = _drop_tiles(_flights(as_gray(gray), mm_per_px))
    gap_px = MERGE_MM / mm_per_px
    clusters = merge_pairs(
        [[f] for f in flights], lambda a, b: _box_gap(_bbox(a), _bbox(b)) < gap_px and _same_going(a, b), operator.add
    )
    return [w for g in clusters if (w := _stairwell(g, mm_per_px)) is not None]


def _flights(gray: NDArray[np.uint8], mm_per_px: float) -> list[_Flight]:
    """Mọi dãy nét song song đều bước, theo từng ô góc 0..175,5°, trước khi bỏ lưới gạch và gộp."""
    seg = _segments(gray, mm_per_px)
    cell = bin_index(seg[:, 5], BIN_DEG)
    out: list[_Flight] = []
    for k in range(round(180.0 / BIN_DEG)):
        theta = k * BIN_DEG
        lines = _bin_lines(seg[cell == k], theta, mm_per_px)
        for g in _link(lines, mm_per_px):
            f = _flight(lines[g], theta, mm_per_px)
            if f is not None:
                out.append(f)
    return out


def _segments(gray: NDArray[np.uint8], mm_per_px: float) -> Array:
    """Đoạn LSD dài `PIECE_MM`..`TREAD_LEN_MM[1]` → [x0, y0, x1, y1, len_px, theta_deg]."""
    seg = with_length_angle(lsd(gray))
    ln = seg[:, 4]
    return seg[(ln >= PIECE_MM / mm_per_px) & (ln <= TREAD_LEN_MM[1] / mm_per_px)]


def _bin_lines(sub: Array, theta: float, mm_per_px: float) -> Array:
    """Nét đã nối của các đoạn thuộc ô góc `theta`, có độ dài bậc, sắp theo offset; ít hơn `MIN_LINES` đoạn → rỗng."""
    if len(sub) < MIN_LINES:
        return np.zeros((0, 3))
    lines = join_family(sub, theta, mm_per_px)
    ln = (lines[:, 2] - lines[:, 1]) * mm_per_px
    return lines[(ln >= TREAD_LEN_MM[0]) & (ln <= TREAD_LEN_MM[1])]


def _link(lines: Array, mm_per_px: float) -> list[list[int]]:
    """Nhóm nét cách nhau một bước và chồng nhau dọc nét; `lines` đã sắp theo offset nên dừng sớm khi quá bước."""
    lo, hi = PITCH_LINK_MM[0] / mm_per_px, PITCH_LINK_MM[1] / mm_per_px
    edges: list[tuple[int, int]] = []
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            gap = lines[j, 0] - lines[i, 0]
            if gap > hi:
                break
            if gap >= lo and _overlap_along(lines[i], lines[j]):
                edges.append((i, j))
    return groups(len(lines), edges, MIN_LINES)


def _overlap_along(a: Array, b: Array) -> bool:
    """Chồng ≥ 60 % nét ngắn và nét ngắn ≥ 60 % nét dài: bậc cùng vế dài gần bằng nhau."""
    la, lb = a[2] - a[1], b[2] - b[1]
    ov = min(a[2], b[2]) - max(a[1], b[1])
    return bool(ov >= 0.6 * min(la, lb) and min(la, lb) >= 0.6 * max(la, lb))


def _flight(lines: Array, theta: float, mm_per_px: float) -> _Flight | None:
    """Kiểm độ đều bước của một thành phần (đã sắp theo offset); hộp dựng từ t0/t1 trung vị và hai nét ngoài cùng."""
    gaps = np.diff(lines[:, 0]) * mm_per_px
    pitch = float(np.median(gaps))
    if not PITCH_OK_MM[0] <= pitch <= PITCH_OK_MM[1]:
        return None
    reg = float(np.mean(np.abs(gaps - pitch) <= 0.2 * pitch))
    if reg < REGULAR_SHARE:
        return None
    u, n = frame(theta)
    t0, t1 = np.median(lines[:, 1]), np.median(lines[:, 2])
    pts = np.array([u * t + n * d for d in (lines[0, 0], lines[-1, 0]) for t in (t0, t1)])
    lens = lines[:, 2] - lines[:, 1]
    lo, hi = pts.min(0), pts.max(0)
    return _Flight(
        box=(float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])),
        n_treads=len(lines),
        pitch_mm=round(pitch, 1),
        angle_deg=round(theta, 1),
        reg=reg,
        len_cv=float(np.std(lens) / np.mean(lens)),
    )


def _overlap(a: Box, b: Box) -> float:
    """Diện tích giao / diện tích hộp nhỏ hơn."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1e-6, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _drop_tiles(flights: list[_Flight]) -> list[_Flight]:
    """Vế bị một vế vuông góc phủ quá nửa hộp là lưới gạch lát: bỏ cả hai."""
    bad: set[int] = set()
    for i, j in itertools.combinations(range(len(flights)), 2):
        a, b = flights[i], flights[j]
        if float(angle_gap(a.angle_deg, b.angle_deg)) > TILE_ANGLE_DEG and _overlap(a.box, b.box) > 0.5:
            bad.update((i, j))
    return [f for k, f in enumerate(flights) if k not in bad]


def _bbox(group: list[_Flight]) -> Box:
    """Hộp bao các vế của một nhóm."""
    b = np.array([f.box for f in group])
    return float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())


def _box_gap(a: Box, b: Box) -> float:
    """Khe lớn nhất theo x hoặc y giữa hai hộp (0 khi chồng nhau)."""
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return max(dx, dy)


def _same_going(a: list[_Flight], b: list[_Flight]) -> bool:
    """Hai nhóm vế cùng bước bậc: so vế nhiều bậc nhất của mỗi nhóm (bước của nó quyết `pitch_mm` của ô thang)."""
    pa, pb = (max(group, key=lambda f: f.n_treads).pitch_mm for group in (a, b))
    return abs(pa - pb) <= SAME_GOING * min(pa, pb)


def _stairwell(group: list[_Flight], mm_per_px: float) -> Stairwell | None:
    """Ô thang của một nhóm vế; quá `WELL_MAX_MM` → None. Điểm tăng theo số bậc, nhân độ đều và độ đồng đều nét."""
    b = _bbox(group)
    short, long_ = sorted(((b[2] - b[0]) * mm_per_px, (b[3] - b[1]) * mm_per_px))
    if short > WELL_MAX_MM[0] or long_ > WELL_MAX_MM[1]:
        return None
    n = sum(f.n_treads for f in group)
    best = max(group, key=lambda f: f.n_treads)
    reg = float(np.mean([f.reg for f in group]))
    score = float(np.clip(0.4 + 0.04 * n, 0, 0.95)) * reg * (1 - min(0.5, best.len_cv))
    return Stairwell(
        box=(round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1)),
        n_treads=n,
        pitch_mm=best.pitch_mm,
        angle_deg=best.angle_deg,
        score=round(score, 3),
        n_flights=len(group),
        kind=tread_kind(n),
    )
