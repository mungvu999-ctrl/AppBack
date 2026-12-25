"""Hàm nền dùng chung cho ba bộ dò thang (NHA-55): đoạn LSD, khung toạ độ theo góc, nối mảnh thẳng hàng, gộp nhóm.

Port từ nhân nghiên cứu `muc3/kernel/stairs_*.py`: ngưỡng và thứ tự duyệt giữ đúng như lúc đo, vì hộp và số bậc ra
phụ thuộc thứ tự gộp. Gói không có sẵn LSD hay nối đoạn theo pháp tuyến nào khác để dùng lại (`walls` dùng Hough
trên mặt nạ, `roofs` đọc vector PDF).
"""

import math
from collections.abc import Callable, Sequence
from typing import Final

import cv2
import numpy as np
from numpy.typing import ArrayLike, NDArray

from packages.vision.stairs.types import Kind

Array = NDArray[np.float64]

JOIN_MM: Final = 120.0
"""Khe dài nhất được nối giữa hai mảnh thẳng hàng: bậc thang bị mũi tên, tay vịn, số bậc cắt ngang (không nối thì
recall 0,12 trên dev)."""
JOIN_MIN_PX: Final = 10.0
"""Khe nối không dưới chừng này px: đầu mũi tên và mép mờ của nét chiếm số px gần như cố định, nên ở tờ thu nhỏ
(can05, 19 mm/px) khe thật 8-9 px đã dài 170 mm. Ở 12,7 mm/px (1:150, 300 dpi) gần đúng bằng `JOIN_MM`."""
JOIN_TOL_MM: Final = 40.0
"""Lệch pháp tuyến lớn nhất (mm, sàn 3 px) để hai mảnh LSD là một nét: LSD bắt hai mép của nét dày thành hai đoạn."""
STAIR_MIN_TREADS: Final = 5
"""Từ 5 bậc là "stair"; 3-4 bậc là "steps", đo dev 7/71 trúng nên tầng sau chỉ dùng "stair"."""


def check_scale(mm_per_px: float) -> None:
    """Thước mm/px phải hữu hạn và dương: 0, âm hay NaN làm mọi ngưỡng mm đổi ra px vô nghĩa (fail-closed)."""
    if not math.isfinite(mm_per_px) or mm_per_px <= 0:
        raise ValueError(f"mm_per_px phải là số dương hữu hạn, nhận {mm_per_px}")


def as_gray(image: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """Ảnh render 8 bit xám hoặc BGR → xám; LSD của OpenCV chỉ nhận CV_8UC1 nên kiểu khác bị từ chối ngay."""
    if image.dtype != np.uint8 or image.ndim not in (2, 3):
        raise ValueError(f"ảnh phải là uint8 xám (H, W) hoặc BGR (H, W, 3), nhận {image.dtype} {image.shape}")
    if image.ndim == 3:
        return np.asarray(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), dtype=np.uint8)
    return image


def lsd(gray: NDArray[np.uint8]) -> Array:
    """Đoạn LSD `(n, 4)` [x0, y0, x1, y1] theo px; ảnh không có nét → mảng rỗng.

    OpenCV 5.0 trả None khi không thấy đoạn nào, 5.1 trả mảng rỗng (NO-821): cả hai là "không nét".
    """
    raw = cv2.createLineSegmentDetector(0).detect(gray)[0]
    if raw is None or len(raw) == 0:
        return np.zeros((0, 4))
    return np.asarray(raw, dtype=np.float64).reshape(-1, 4)


def with_length_angle(seg: Array) -> Array:
    """Thêm cột độ dài (px) và góc hướng ∈ [0, 180) độ: `(n, 4)` → `(n, 6)`, góc không phân biệt chiều vẽ."""
    dx, dy = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    return np.column_stack([seg, np.hypot(dx, dy), np.degrees(np.arctan2(dy, dx)) % 180.0])


def angle_gap(a: ArrayLike, b: ArrayLike) -> Array:
    """Độ lệch góc hướng ∈ [0, 90] độ: 1° và 179° cách nhau 2°, không phải 178°."""
    return np.abs((np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64) + 90.0) % 180.0 - 90.0)


def bin_index(theta_deg: Array, step_deg: float) -> NDArray[np.int64]:
    """Ô góc gần nhất của từng hướng ∈ [0, 180): tâm ô là bội của `step_deg`, 180° quấn về ô 0.

    Mỗi đoạn vào đúng một ô (NO-868: phép chọn "lệch ≤ nửa ô" đưa đoạn nằm đúng biên vào hai ô kề, nên nét 90° trên lưới
    4° bị đếm hai lần). `step_deg` phải chia hết 90 để 0° và 90° — hai hướng bản vẽ dùng nhiều nhất — cùng là tâm ô.
    """
    return np.round(theta_deg / step_deg).astype(np.int64) % round(180.0 / step_deg)


def frame(theta_deg: float) -> tuple[Array, Array]:
    """Khung (u dọc nét, n pháp tuyến) của hướng `theta_deg`; mọi phép chiếu của bộ dò dùng chung quy ước này."""
    r = math.radians(theta_deg)
    return np.array([math.cos(r), math.sin(r)]), np.array([-math.sin(r), math.cos(r)])


def project(seg: Array, theta_deg: float) -> tuple[Array, Array, Array]:
    """Offset pháp tuyến của trung điểm và [t0, t1] dọc hướng `theta_deg` cho các đoạn cùng một ô góc."""
    u, n = frame(theta_deg)
    p0, p1 = seg[:, 0:2], seg[:, 2:4]
    a, b = p0 @ u, p1 @ u
    return ((p0 + p1) / 2) @ n, np.minimum(a, b), np.maximum(a, b)


def join_pieces(d: Array, t0: Array, t1: Array, tol: float, gap: float) -> Array:
    """Nối mảnh của cùng một nét (lệch pháp tuyến < `tol`, chồng hoặc khe ≤ `gap`) → hàng [d, t0, t1].

    Duyệt theo t0 tăng dần và gắn vào nét đầu tiên khớp; offset là trung bình theo độ dài. Thứ tự này quyết định nét
    nào hút mảnh nào, giữ nguyên như nhân đã đo. Tìm "nét đầu tiên khớp" bằng mặt nạ numpy trên các nét đã có
    (PERF: vòng Python cũ gọi `abs` ~774k lần mỗi trang); phép tính float64 và thứ tự cộng giữ y như vòng cũ.
    """
    keep = np.empty((len(d), 3), dtype=np.float64)
    count = 0
    for i in np.argsort(t0):
        live = keep[:count]
        hit = np.flatnonzero((np.abs(d[i] - live[:, 0]) < tol) & (t0[i] - live[:, 2] <= gap))
        if hit.size:
            k = live[hit[0]]
            w0, w1 = k[2] - k[1], t1[i] - t0[i]
            k[0] = (k[0] * w0 + d[i] * w1) / (w0 + w1)
            k[2] = max(k[2], t1[i])
        else:
            keep[count] = d[i], t0[i], t1[i]
            count += 1
    return keep[:count].copy()


def join_family(seg: Array, theta_deg: float, mm_per_px: float) -> Array:
    """Nét đã nối của một hướng, sắp theo offset pháp tuyến — đầu vào chung của bộ dò thẳng và bộ lọc."""
    d, t0, t1 = project(seg, theta_deg)
    lines = join_pieces(d, t0, t1, tol=max(3.0, JOIN_TOL_MM / mm_per_px), gap=max(JOIN_MIN_PX, JOIN_MM / mm_per_px))
    return lines[np.argsort(lines[:, 0])]


def _root(parent: list[int], item: int) -> int:
    """Đại diện nhóm trong union-find (có nén đường đi)."""
    while parent[item] != item:
        parent[item] = parent[parent[item]]
        item = parent[item]
    return item


def groups(n: int, edges: Sequence[tuple[int, int]], min_size: int) -> list[list[int]]:
    """Thành phần liên thông của `n` đỉnh có ≥ `min_size` phần tử; nhóm sắp theo chỉ số nhỏ nhất, phần tử tăng dần."""
    parent = list(range(n))
    for i, j in edges:
        parent[_root(parent, i)] = _root(parent, j)
    out: dict[int, list[int]] = {}
    for i in range(n):
        out.setdefault(_root(parent, i), []).append(i)
    return [g for g in out.values() if len(g) >= min_size]


def _first_pair[T](items: Sequence[T], joinable: Callable[[T, T], bool]) -> tuple[int, int] | None:
    """Cặp (i, j), i < j, đầu tiên theo thứ tự duyệt hàng rồi cột mà `joinable` nhận."""
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if joinable(items[i], items[j]):
                return i, j
    return None


def merge_pairs[T](items: Sequence[T], joinable: Callable[[T, T], bool], join: Callable[[T, T], T]) -> list[T]:
    """Gộp cặp đầu tiên khớp rồi duyệt lại từ đầu tới khi không còn cặp nào.

    Khác union-find theo cặp gốc: phần tử đã gộp (hộp lớn hơn) có thể với tới phần tử mà từng thành viên cũ không
    với tới. Nhân đo theo đúng cách này nên giữ nguyên; O(n³) chấp nhận được vì mỗi trang chỉ vài chục vế thang.
    """
    out = list(items)
    while (pair := _first_pair(out, joinable)) is not None:
        i, j = pair
        out[i] = join(out[i], out.pop(j))
    return out


def tread_kind(n_treads: int) -> Kind:
    """Loại "stair" khi đủ `STAIR_MIN_TREADS` bậc, ngược lại "steps" (bậc ngoài nhà, phần lớn là nhiễu)."""
    return "stair" if n_treads >= STAIR_MIN_TREADS else "steps"
