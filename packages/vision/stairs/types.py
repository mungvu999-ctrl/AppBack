"""Kiểu kết quả của bộ dò thang theo ảnh (NHA-55): hộp theo px trang, kích thước theo mm.

Dataclass thuần, không nhập `packages.domain`: `cores.Detection` (K-32e) dựng lại được trực tiếp từ các trường ở đây
(`box` x `mm_per_px`, `n_treads`, `kind`, `angle_deg`, `pitch_mm`, `reason`), nơi nối pipeline làm việc đổi đơn vị.
"""

from dataclasses import dataclass
from typing import Literal

Box = tuple[float, float, float, float]
"""Hộp `(x0, y0, x1, y1)` theo px của ảnh đưa vào."""
Kind = Literal["stair", "steps"]
CurvedKind = Literal["spiral", "winder", "curved"]


@dataclass(frozen=True, slots=True)
class Stairwell:
    """Một ô thang thẳng: các vế bậc song song cách đều gộp lại khi cách nhau < 700 mm.

    `pitch_mm`, `angle_deg` lấy từ vế nhiều bậc nhất (góc của nét bậc, bội 4,5°). `score` là heuristic chưa hiệu chỉnh.
    `merged` = số ô đã nối đầu-đuôi bởi `merge_flights` (1 = chưa nối). Chỉ `kind == "stair"` dùng được ở tầng sau.
    """

    box: Box
    n_treads: int
    pitch_mm: float
    angle_deg: float
    score: float
    n_flights: int
    kind: Kind
    merged: int = 1


@dataclass(frozen=True, slots=True)
class TextBox:
    """Một dòng chữ OCR trên ảnh: nội dung và hộp px, cho phép thử "bảng" và "số bậc" của `filter_stairs`."""

    text: str
    box: Box


@dataclass(frozen=True, slots=True)
class StairCheck:
    """Phán quyết của `filter_stairs` cho một ô thang.

    `reason` = "ok" hoặc các mục "<loại>: <chi tiết>" nối bằng "; " (loại ∈ hatch, table, grid, continues, wide) —
    `cores.detect.is_dropped` đọc đúng dạng này. `evidence` ⊂ {landing, two flights, arrow along run, break line,
    step numbers, wall along side}. `stair_score` ≤ 0,25 khi có lý do loại; không dùng riêng nó cho ngưỡng ≥ 0,9.
    """

    well: Stairwell
    keep: bool
    reason: str
    stair_score: float
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CurvedStair:
    """Một quạt bậc toả tròn (thang xoắn, cong, bậc rẽ quạt): hộp và tâm theo px, bán kính theo mm.

    `kind`: spiral (quét ≥ 200°), winder (≤ 6 bậc, quét ≤ 110°), còn lại curved. `n_treads` = 4 phần lớn là nhiễu
    (hoa gió, ô gạch): tầng sau dùng ≥ 5, hoặc ≥ 8 cho một phiếu "chắc có thang".
    """

    box: Box
    centre: tuple[float, float]
    n_treads: int
    step_deg: float
    r_inner_mm: int
    r_outer_mm: int
    kind: CurvedKind
    score: float
