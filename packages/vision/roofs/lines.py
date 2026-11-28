"""Nét hip / valley / ridge của hình mặt bằng mái đọc từ đoạn thẳng vector PDF (NHA-13, thiết kế §2.C Câu 1).

Chỉ là **tín hiệu nội bộ**: chưa có đáp án nào để đo (đáp án mái không có gable/hip/shed hay hình học, dữ liệu đo là
ảnh), nên kết quả chỉ được lưu làm bằng chứng (`machine.roofLines`), không quyết dạng mái. Luật, theo hình học mái
trên đường bao vuông góc:

1. Chỉ đoạn nằm trong khung hình, dài ≥ `MIN_LEN` cạnh ngắn của khung (bỏ gạch kích thước, chữ SHX), gộp nét trùng.
2. **Góc** = điểm mà một đoạn ngang và một đoạn dọc cùng dừng. Đường chéo (30°-60°) đi từ góc vào góc phần tư hai
   cạnh mở ra là **hip** (góc lồi); đi ngược hẳn hai cạnh là **valley** (góc lõm). Góc có cạnh đi cả hai phía (ngã
   tư) bỏ, không đoán.
3. Đầu kia (đầu trong) không được là góc (ô trống đánh chéo X là góc tới góc) và phải gặp đầu một đoạn khác (nóc,
   hip khác): gạch chéo sàn mái dừng giữa cạnh thì rớt. Valley còn phải gặp đầu trong của một hip — đường dẫn ghi
   chú đi ra ngoài góc lồi trông y hệt valley nếu chỉ nhìn quanh góc.
4. **Ridge** = đoạn thẳng trục mà cả hai đầu gặp đầu trong của hip/valley. ≥ 2 hip → gợi ý `hip`.

`machine.roofLines` luôn có `status`: `ok` (đã đọc, kể cả 0 đường), `scan` (trang quét), `degenerate` (khung hình suy
biến); tầng gọi thêm `error`, `missing`, `notPdf` — "không đọc được" không bao giờ trông như "đọc mà không thấy".

shortcut: nhà xoay lệch trục trang (không có cạnh thẳng trục) và mái hai mái (nóc trùng nét lợp ngói, lưới trục) không
cho tín hiệu nào; đổi khi có bộ PDF vector có nhãn dạng mái (NO-671).
"""

import itertools
import math
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Final, Literal

import numpy as np
from numpy.typing import NDArray

from packages.vision.preprocess.pdf_vector import PLAN_MIN_IMAGE_RATIO, PdfPageVectors

__all__ = ["MAX_EVIDENCE", "RoofLines", "roof_lines", "view_roof_lines"]

type Line = tuple[float, float, float, float]
"""Đoạn `(x0, y0, x1, y1)` theo point hiển thị; hip/valley ghi đầu ở góc trước."""
type Point = tuple[float, float]
type Box = tuple[float, float, float, float]

MIN_LEN: Final = 0.05
"""Đoạn ngắn hơn 5 % cạnh ngắn của khung hình bị bỏ: dấu gạch kích thước, mũi tên, nét chữ SHX cỡ 1 %."""
SNAP: Final = 0.005
"""Hai đầu nét cách nhau dưới 0,5 % cạnh ngắn là một điểm (CAD xuất đúng tuyệt đối; chừa sai số làm tròn)."""
AXIS_TOL_DEG: Final = 2.0
DIAGONAL_DEG: Final = (30.0, 60.0)
"""Hip/valley của mái đều dốc nằm đúng 45° trên mặt bằng; hai mặt khác dốc lệch khỏi 45°, 30°-60° phủ dốc gấp đôi."""
MAX_EVIDENCE: Final = 64
"""Trần số đường bằng chứng ghi vào `machine` (JSONB của hình): mái thật vài chục đường. Cắt theo vòng hip, valley,
ridge xen nhau nên loại nào cũng còn đại diện."""
_DIGITS: Final = 4


@dataclass(frozen=True, slots=True)
class RoofLines:
    """Đường mái đọc được trong một khung hình (point hiển thị) và gợi ý dạng mái suy từ chúng."""

    hips: tuple[Line, ...]
    valleys: tuple[Line, ...]
    ridges: tuple[Line, ...]

    @property
    def hint(self) -> Literal["hip"] | None:
        """`"hip"` khi có ≥ 2 hip (mái bốn mái, hay hai đầu hồi chéo); không có gợi ý nào khác (không đoán gable)."""
        return "hip" if len(self.hips) >= 2 else None

    def to_json(self, box: Box) -> dict[str, Any]:
        """Dạng lưu `machine.roofLines` (`status: ok`): số đường, gợi ý, ≤ `MAX_EVIDENCE` đường theo tỉ lệ khung hình
        (0..1), lấy xen kẽ hip, valley, ridge."""
        x0, y0, x1, y1 = box
        width, height = x1 - x0, y1 - y0

        def rel(line: Line) -> list[float]:
            """Một đường theo tỉ lệ khung."""
            origin, scale = (x0, y0, x0, y0), (width, height, width, height)
            return [round((v - o) / s, _DIGITS) for v, o, s in zip(line, origin, scale, strict=True)]

        named = [("hip", self.hips), ("valley", self.valleys), ("ridge", self.ridges)]
        groups = [[[kind, *rel(line)] for line in group] for kind, group in named]
        lines = [row for rows in itertools.zip_longest(*groups) for row in rows if row is not None][:MAX_EVIDENCE]
        counts = {"hips": len(self.hips), "valleys": len(self.valleys), "ridges": len(self.ridges)}
        return {"status": "ok", "hint": self.hint, **counts, "lines": lines}


class _Ends:
    """Chỉ mục đầu nét theo lưới ô `tol`: tìm mọi đầu nét cách một điểm ≤ `tol` trong O(1)."""

    def __init__(self, tol: float) -> None:
        """Chỉ mục rỗng với bán kính gộp `tol` (> 0)."""
        self._tol = tol
        self._cells: defaultdict[tuple[int, int], list[tuple[int, Point, Point]]] = defaultdict(list)

    def _cell(self, point: Point) -> tuple[int, int]:
        """Ô lưới chứa `point`."""
        return math.floor(point[0] / self._tol), math.floor(point[1] / self._tol)

    def add(self, key: int, line: Line) -> None:
        """Thêm hai đầu của `line` dưới mã `key`, mỗi đầu kèm đầu kia."""
        a, b = (line[0], line[1]), (line[2], line[3])
        self._cells[self._cell(a)].append((key, a, b))
        self._cells[self._cell(b)].append((key, b, a))

    def at(self, point: Point) -> Iterator[tuple[int, Point]]:
        """`(mã, đầu kia)` của mọi nét có một đầu cách `point` ≤ `tol` (xét 3 x 3 ô quanh nó)."""
        cx, cy = self._cell(point)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for key, end, other in self._cells.get((cx + dx, cy + dy), ()):
                    if math.dist(end, point) <= self._tol:
                        yield key, other


def _unique(rows: NDArray[np.float64], tol: float) -> list[Line]:
    """Đoạn không trùng (cùng hai đầu sau khi làm tròn về lưới `tol`, không kể chiều vẽ), giữ thứ tự gặp đầu."""
    seen: dict[tuple[int, ...], Line] = {}
    for x0, y0, x1, y1 in rows.tolist():
        a, b = sorted(((x0, y0), (x1, y1)))
        seen.setdefault((round(a[0] / tol), round(a[1] / tol), round(b[0] / tol), round(b[1] / tol)), (x0, y0, x1, y1))
    return list(seen.values())


def _select(segments: NDArray[np.float64], box: Box, size: float) -> tuple[list[Line], list[Line]]:
    """`(đoạn thẳng trục, đường chéo)` nằm trong `box` và đủ dài, đã gộp nét trùng."""
    tol = SNAP * size
    p = segments[:, :4]
    xs, ys = p[:, [0, 2]], p[:, [1, 3]]
    inside = ((xs >= box[0] - tol) & (xs <= box[2] + tol) & (ys >= box[1] - tol) & (ys <= box[3] + tol)).all(axis=1)
    dx, dy = p[:, 2] - p[:, 0], p[:, 3] - p[:, 1]
    angle = np.degrees(np.arctan2(np.abs(dy), np.abs(dx)))
    keep = inside & (np.hypot(dx, dy) >= MIN_LEN * size)
    axis = keep & ((angle <= AXIS_TOL_DEG) | (angle >= 90.0 - AXIS_TOL_DEG))
    diagonal = keep & (angle >= DIAGONAL_DEG[0]) & (angle <= DIAGONAL_DEG[1])
    return _unique(p[axis], tol), _unique(p[diagonal], tol)


def _sign(value: float) -> int:
    """Dấu của một hiệu toạ độ (0 khi bằng nhau)."""
    return (value > 0) - (value < 0)


def _corner(end: Point, toward: Point, axis: list[Line], ends: _Ends) -> Literal["hip", "valley"] | None:
    """Loại góc ở `end` cho đường chéo đi về `toward`: hip (vào góc phần tư hai cạnh), valley (ngược hai cạnh)."""
    horizontal: set[int] = set()
    vertical: set[int] = set()
    for key, other in ends.at(end):
        x0, y0, x1, y1 = axis[key]
        if abs(x1 - x0) >= abs(y1 - y0):
            horizontal.add(_sign(other[0] - end[0]))
        else:
            vertical.add(_sign(other[1] - end[1]))
    sx, sy = _sign(toward[0] - end[0]), _sign(toward[1] - end[1])
    hip = sx in horizontal and sy in vertical
    valley = -sx in horizontal and -sy in vertical
    if hip == valley:  # không phải góc, hay ngã tư: không đoán
        return None
    return "hip" if hip else "valley"


def _classify(diagonals: list[Line], axis: list[Line], tol: float) -> tuple[list[Line], list[Line]]:
    """`(hip, valley)` theo luật 2-3 của module, mỗi đường ghi đầu ở góc trước.

    Đầu có đường chéo khác cùng dừng không phải góc của mép mái: chỗ hip gặp valley dưới hai nóc vuông góc (mái
    chữ L) cũng có một nét ngang và một nét dọc cùng dừng.
    """
    axis_ends, diagonal_ends, all_ends = _Ends(tol), _Ends(tol), _Ends(tol)
    for key, line in enumerate(axis):
        axis_ends.add(key, line)
        all_ends.add(key, line)
    for key, line in enumerate(diagonals, start=len(axis)):
        diagonal_ends.add(key, line)
        all_ends.add(key, line)

    def kind_at(key: int, end: Point, toward: Point) -> Literal["hip", "valley"] | None:
        """Loại góc ở `end`, hay `None` khi một đường chéo khác cũng dừng ở đó."""
        if any(other != key for other, _ in diagonal_ends.at(end)):
            return None
        return _corner(end, toward, axis, axis_ends)

    found: dict[str, list[Line]] = {"hip": [], "valley": []}
    for key, (x0, y0, x1, y1) in enumerate(diagonals, start=len(axis)):
        a, b = (x0, y0), (x1, y1)
        at_a, at_b = kind_at(key, a, b), kind_at(key, b, a)
        if at_a is not None and at_b is None:
            corner, inner, kind = a, b, at_a
        elif at_b is not None and at_a is None:
            corner, inner, kind = b, a, at_b
        else:  # không góc nào, hay góc tới góc (ô trống đánh X)
            continue
        if any(other != key for other, _ in all_ends.at(inner)):
            found[kind].append((*corner, *inner))
    hip_inner = _inner_ends(found["hip"], tol)
    valleys = [line for line in found["valley"] if any(hip_inner.at((line[2], line[3])))]
    return found["hip"], valleys


def _inner_ends(lines: list[Line], tol: float) -> _Ends:
    """Chỉ mục đầu trong (đầu thứ hai) của các hip/valley."""
    ends = _Ends(tol)
    for key, (_x0, _y0, x1, y1) in enumerate(lines):
        ends.add(key, (x1, y1, x1, y1))
    return ends


def _ridges(axis: Iterable[Line], inner: _Ends) -> list[Line]:
    """Đoạn thẳng trục có cả hai đầu gặp đầu trong của hip/valley."""
    return [line for line in axis if any(inner.at(line[:2])) and any(inner.at(line[2:]))]


def roof_lines(segments: NDArray[np.float64], box: Box) -> RoofLines | None:
    """Hip, valley, ridge trong khung `box` (point hiển thị) từ mảng `(n, 5)` của `PdfPageVectors.segments`.

    Khung suy biến (cạnh ≤ 0) → `None`, không bao giờ là "0 đường"; không có đoạn nào → `RoofLines` rỗng.
    """
    size = min(box[2] - box[0], box[3] - box[1])
    if size <= 0:
        return None
    tol = SNAP * size
    axis, diagonals = _select(segments, box, size)
    hips, valleys = _classify(diagonals, axis, tol)
    return RoofLines(tuple(hips), tuple(valleys), tuple(_ridges(axis, _inner_ends(hips + valleys, tol))))


def view_roof_lines(vectors: PdfPageVectors, crop: tuple[float, float, float, float]) -> dict[str, Any]:
    """`machine.roofLines` của hình `crop` (x, y, rộng, cao theo tỉ lệ trang) trên trang đã đọc `vectors`.

    Trang quét (ảnh nhúng phủ ≥ `PLAN_MIN_IMAGE_RATIO`) không có nét để đọc → `{"status": "scan"}`; khung suy biến →
    `{"status": "degenerate"}`. Thuần, không mở PDF: người gọi đọc `pdf_page_vectors` một lần cho mọi hình của trang.
    """
    if vectors.image_ratio >= PLAN_MIN_IMAGE_RATIO:
        return {"status": "scan"}
    x, y, width, height = crop
    w_pt, h_pt = vectors.width_pt, vectors.height_pt
    box = (x * w_pt, y * h_pt, (x + width) * w_pt, (y + height) * h_pt)
    found = roof_lines(vectors.segments, box)
    return {"status": "degenerate"} if found is None else found.to_json(box)
