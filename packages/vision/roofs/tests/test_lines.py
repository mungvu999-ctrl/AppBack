"""Nét hip/valley/ridge đọc từ đoạn thẳng vector của hình mặt bằng mái (NHA-13).

Toạ độ là point hiển thị (gốc trên-trái, y xuống) như `PdfPageVectors.segments`. Ca tổng hợp theo hình học mái thật:
mái bốn mái trên chữ nhật, mái chữ L có khe mái, mái hai mái (không đọc được gì), mái bằng gạch chéo, nét kích thước.
"""

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.preprocess.pdf_vector import pdf_page_vectors
from packages.vision.preprocess.tests.synthetic import make_pdf, scan_ops
from packages.vision.roofs import lines as module
from packages.vision.roofs.lines import RoofLines, roof_lines, view_roof_lines

type Seg = tuple[float, float, float, float]

BOX: tuple[float, float, float, float] = (-20.0, -20.0, 220.0, 220.0)
RECT_EDGES: list[Seg] = [(0, 0, 200, 0), (200, 0, 200, 100), (200, 100, 0, 100), (0, 100, 0, 0)]
HIP_ROOF: list[Seg] = [
    *RECT_EDGES,
    (0, 0, 50, 50),
    (0, 100, 50, 50),
    (200, 0, 150, 50),
    (200, 100, 150, 50),
    (50, 50, 150, 50),
]
L_HIP_ROOF: list[Seg] = [
    (0, 0, 200, 0),
    (200, 0, 200, 100),
    (200, 100, 100, 100),
    (100, 100, 100, 200),
    (100, 200, 0, 200),
    (0, 200, 0, 0),
    (0, 0, 50, 50),
    (200, 0, 150, 50),
    (200, 100, 150, 50),
    (100, 200, 50, 150),
    (0, 200, 50, 150),
    (100, 100, 50, 50),  # khe mái từ góc lõm
    (50, 50, 150, 50),
    (50, 50, 50, 150),
]


def segs(lines: list[Seg], width: float = 0.5) -> NDArray[np.float64]:
    """Mảng `(n, 5)` như `pdf_page_vectors` (bề dày nét như nhau)."""
    return np.array([(*line, width) for line in lines], dtype=np.float64).reshape(-1, 5)


def read_box(segments: NDArray[np.float64], box: tuple[float, float, float, float]) -> RoofLines:
    """`roof_lines` trên khung không suy biến (luôn có kết quả)."""
    found = roof_lines(segments, box)
    assert found is not None
    return found


def counts(found: RoofLines | None) -> tuple[int, int, int]:
    """`(số hip, số valley, số ridge)` của một kết quả có thật (khung không suy biến)."""
    assert found is not None
    return len(found.hips), len(found.valleys), len(found.ridges)


def test_hip_roof_on_rectangle() -> None:
    """Bốn đường chéo từ bốn góc lồi vào hai đầu nóc → 4 hip, 1 ridge, gợi ý `hip`."""
    found = read_box(segs(HIP_ROOF), BOX)
    assert counts(found) == (4, 0, 1)
    assert found.hint == "hip"


def test_l_shaped_hip_roof_has_a_valley() -> None:
    """Chữ L: góc lõm cho khe mái (valley), năm góc lồi cho hip, hai nóc nối các đầu trong."""
    found = read_box(segs(L_HIP_ROOF), BOX)
    assert counts(found) == (5, 1, 2)
    assert found.valleys == ((100.0, 100.0, 50.0, 50.0),)
    assert found.hint == "hip"


def test_duplicate_strokes_count_once() -> None:
    """Nét viền và cạnh vùng tô cùng chỗ (CAD xuất cả hai), kể cả vẽ ngược chiều, chỉ tính một lần."""
    flipped = [(x1, y1, x0, y0) for x0, y0, x1, y1 in HIP_ROOF]
    assert counts(roof_lines(segs(HIP_ROOF + flipped + HIP_ROOF), BOX)) == (4, 0, 1)


@pytest.mark.parametrize(("start", "hips"), [((0.5, 0.3), 4), ((2.0, 0.0), 3)])
def test_corner_snap_tolerance(start: tuple[float, float], hips: int) -> None:
    """Đầu hip lệch góc dưới `SNAP` (0,5 % của 240 = 1,2 pt) vẫn là góc; lệch 2 pt thì không còn là góc."""
    moved = [(*start, 50.0, 50.0) if line == (0, 0, 50, 50) else line for line in HIP_ROOF]
    assert counts(roof_lines(segs(moved), BOX)) == (hips, 0, 1)


def test_gable_roof_gives_no_hint() -> None:
    """Mái hai mái: nóc chạy suốt từ mép tới mép, không đường chéo → không đọc được gì (không đoán gable)."""
    found = read_box(segs([*RECT_EDGES, (0, 50, 200, 50)]), BOX)
    assert counts(found) == (0, 0, 0)
    assert found.hint is None


def test_flat_roof_hatch_is_not_a_hip() -> None:
    """Gạch chéo 45° của sàn mái: hai nét đi qua đúng góc nhưng đầu kia rơi giữa cạnh (không gặp đầu nét nào)."""
    hatch = [(float(x), 0.0, x - 100.0, 100.0) for x in range(100, 201, 20)]
    assert counts(roof_lines(segs(RECT_EDGES + hatch), BOX)) == (0, 0, 0)


def test_opening_cross_is_not_a_hip() -> None:
    """Ô trống đánh dấu chéo chữ X (hai đường chéo góc tới góc): cả hai đầu là góc nên không phải hip."""
    square: list[Seg] = [(60, 20, 140, 20), (140, 20, 140, 100), (140, 100, 60, 100), (60, 100, 60, 20)]
    cross: list[Seg] = [(60, 20, 140, 100), (140, 20, 60, 100)]
    assert counts(roof_lines(segs(square + cross), BOX)) == (0, 0, 0)


def test_short_dimension_ticks_are_ignored() -> None:
    """Dấu gạch 45° ở đầu đường kích thước ngắn hơn trần độ dài: không thành hip dù nằm ngay góc nét."""
    dims: list[Seg] = [
        (0, 150, 200, 150),
        (0, 150, 0, 140),
        (200, 150, 200, 140),
        (0, 150, 3, 147),
        (200, 150, 197, 147),
    ]
    assert counts(roof_lines(segs(RECT_EDGES + dims), BOX)) == (0, 0, 0)


def test_diagonal_leaving_the_corner_outward_is_not_a_valley() -> None:
    """Đường chéo đi ra ngoài góc lồi (đường dẫn ghi chú) giống hệt khe mái ở góc lõm khi chỉ nhìn quanh góc: khe
    mái phải gặp đầu trong của một hip, đường dẫn thì không."""
    leader: list[Seg] = [(0, 0, -15, -15), (-15, -15, -15, 10)]
    assert counts(roof_lines(segs(RECT_EDGES + leader), BOX)) == (0, 0, 0)


def test_cross_junction_corner_is_ambiguous() -> None:
    """Hai cạnh chạy tiếp qua góc (ngã tư): góc vừa lồi vừa lõm theo luật nên bỏ, không đoán."""
    through: list[Seg] = [(0, 0, -15, 0), (0, 0, 0, -15)]
    assert counts(roof_lines(segs(HIP_ROOF + through), BOX)) == (3, 0, 1)


def test_lines_outside_the_view_box_are_ignored() -> None:
    """Chỉ đoạn nằm trong khung hình: mái vẽ ở hình bên cạnh không lẫn vào."""
    shifted = [(x0 + 500, y0, x1 + 500, y1) for x0, y0, x1, y1 in HIP_ROOF]
    assert counts(roof_lines(segs(shifted), BOX)) == (0, 0, 0)


def test_rotated_building_gives_nothing() -> None:
    """shortcut: nhà xoay lệch trục trang không có cạnh thẳng trục nào nên không đọc (không đoán sai)."""
    cos, sin = math.cos(math.radians(20)), math.sin(math.radians(20))

    def turn(x: float, y: float) -> tuple[float, float]:
        """Quay quanh gốc 20°."""
        return x * cos - y * sin + 40, x * sin + y * cos

    turned = [(*turn(x0, y0), *turn(x1, y1)) for x0, y0, x1, y1 in HIP_ROOF]
    assert counts(roof_lines(segs(turned), BOX)) == (0, 0, 0)


def test_empty_and_degenerate_inputs() -> None:
    """Không đoạn nào → kết quả rỗng thật; khung suy biến → `None`, không bao giờ trông như "0 hip"."""
    assert counts(roof_lines(segs([]), BOX)) == (0, 0, 0)
    assert roof_lines(segs(HIP_ROOF), (10.0, 10.0, 10.0, 90.0)) is None


def test_to_json_is_view_relative_and_interleaves_when_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON lưu `machine.roofLines`: `status: ok`, số đường, gợi ý, đường theo tỉ lệ khung hình lấy xen kẽ hip, valley,
    ridge — cắt ở trần vẫn còn nóc."""
    box = (0.0, 0.0, 200.0, 100.0)
    found = roof_lines(segs(HIP_ROOF), box)
    assert found is not None
    doc = found.to_json(box)
    assert {key: doc[key] for key in ("status", "hint", "hips", "valleys", "ridges")} == {
        "status": "ok",
        "hint": "hip",
        "hips": 4,
        "valleys": 0,
        "ridges": 1,
    }
    assert doc["lines"][:2] == [["hip", 0.0, 0.0, 0.25, 0.5], ["ridge", 0.25, 0.5, 0.75, 0.5]]
    assert len(doc["lines"]) == 5
    monkeypatch.setattr(module, "MAX_EVIDENCE", 2)
    assert [row[0] for row in found.to_json(box)["lines"]] == ["hip", "ridge"]
    empty: dict[str, Any] = {"status": "ok", "hint": None, "hips": 0, "valleys": 0, "ridges": 0, "lines": []}
    assert RoofLines((), (), ()).to_json(box) == empty


# ---------------------------------------------------------------- từ PDF thật
SIZE = (600.0, 400.0)


def pdf_ops(lines: list[Seg], to_pdf: Callable[[float, float], tuple[float, float]]) -> bytes:
    """Lệnh `m l S` cho các đoạn cho theo toạ độ hiển thị; `to_pdf` đổi một điểm hiển thị sang toạ độ PDF."""
    return b"".join(b"%g %g m %g %g l S\n" % (*to_pdf(x0, y0), *to_pdf(x1, y1)) for x0, y0, x1, y1 in lines)


def upright(dx: float, dy: float) -> Callable[[float, float], tuple[float, float]]:
    """Trang không xoay khổ `SIZE`, hình dời `(dx, dy)` point hiển thị: PDF có gốc dưới-trái."""
    return lambda x, y: (x + dx, SIZE[1] - y - dy)


def read(data: bytes, crop: tuple[float, float, float, float]) -> dict[str, Any]:
    """`machine.roofLines` của khung `crop` trên trang 0, đọc nét như tầng gọi (không trích chữ)."""
    return view_roof_lines(pdf_page_vectors(data, 0, with_text=False), crop)


def test_pdf_view_crop_of_a_vector_page() -> None:
    """Mái bốn mái chạm mép phải trang: khung nửa phải (x + rộng = 1,0) ra gợi ý `hip`, khung nửa trái không có gì."""
    data = make_pdf(1, size=SIZE, ops=pdf_ops(HIP_ROOF, upright(400, 50)))
    right, left = read(data, (0.5, 0.0, 0.5, 1.0)), read(data, (0.0, 0.0, 0.5, 1.0))
    assert (right["status"], right["hint"], right["hips"], right["ridges"]) == ("ok", "hip", 4, 1)
    assert (left["status"], left["hint"], left["hips"]) == ("ok", None, 0)


def test_pdf_rotated_page_uses_display_frame() -> None:
    """`/Rotate 90`: điểm hiển thị `(x, y)` là điểm PDF `(y, x)`, khổ hiển thị 400 x 600; toạ độ bằng chứng theo khung
    hiển thị đó (như ảnh trang người duyệt thấy)."""
    data = make_pdf(1, size=SIZE, rotate=90, ops=pdf_ops(HIP_ROOF, lambda x, y: (y + 50, x + 50)))
    doc = read(data, (0.0, 0.0, 1.0, 1.0))
    assert (doc["hips"], doc["ridges"]) == (4, 1)
    assert doc["lines"][0] == ["hip", 0.125, 0.0833, 0.25, 0.1667]


def test_pdf_offset_cropbox_uses_display_frame() -> None:
    """`/CropBox [100 50 700 450]` trên khổ 700 x 500: gốc hiển thị là góc trên-trái của CropBox, khổ 600 x 400."""
    ops = pdf_ops(HIP_ROOF, lambda x, y: (x + 50 + 100, 450 - y - 50))
    doc = read(make_pdf(1, size=(700.0, 500.0), crop=(100, 50, 700, 450), ops=ops), (0.0, 0.0, 1.0, 1.0))
    assert (doc["hips"], doc["ridges"]) == (4, 1)
    assert doc["lines"][0] == ["hip", 0.0833, 0.125, 0.1667, 0.25]


def test_pdf_scan_and_degenerate_crop_have_a_status() -> None:
    """Trang quét → `scan`; khung rộng 0 → `degenerate`: cả hai khác "đã đọc mà không thấy" (`ok`, 0 đường)."""
    scan = make_pdf(1, size=SIZE, ops=scan_ops(SIZE) + pdf_ops(HIP_ROOF, upright(350, 50)))
    vector = make_pdf(1, size=SIZE, ops=pdf_ops(HIP_ROOF, upright(350, 50)))
    assert read(scan, (0.0, 0.0, 1.0, 1.0)) == {"status": "scan"}
    assert read(vector, (0.5, 0.0, 0.0, 1.0)) == {"status": "degenerate"}


def test_page_vectors_without_text_keeps_the_lines() -> None:
    """`with_text=False` bỏ lớp chữ (rỗng) mà nét giữ nguyên như khi có chữ."""
    data = make_pdf(1, size=SIZE, ops=pdf_ops(HIP_ROOF, upright(350, 50)) + b"BT /F1 12 Tf 20 20 Td (MAI) Tj ET\n")
    full, lean = pdf_page_vectors(data, 0), pdf_page_vectors(data, 0, with_text=False)
    assert "MAI" in full.text
    assert lean.text == ""
    assert np.array_equal(full.segments, lean.segments)
