"""Nét hip/valley/ridge đọc từ đoạn thẳng vector của hình mặt bằng mái (NHA-13).

Toạ độ là point hiển thị (gốc trên-trái, y xuống) như `PdfPageVectors.segments`. Ca tổng hợp theo hình học mái thật:
mái bốn mái trên chữ nhật, mái chữ L có khe mái, mái hai mái (không đọc được gì), mái bằng gạch chéo, nét kích thước.
"""

import math

import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.preprocess.tests.synthetic import make_pdf, scan_ops
from packages.vision.roofs import lines as module
from packages.vision.roofs.lines import RoofLines, pdf_roof_lines, roof_lines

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


def counts(found: RoofLines) -> tuple[int, int, int]:
    """`(số hip, số valley, số ridge)`."""
    return len(found.hips), len(found.valleys), len(found.ridges)


def test_hip_roof_on_rectangle() -> None:
    """Bốn đường chéo từ bốn góc lồi vào hai đầu nóc → 4 hip, 1 ridge, gợi ý `hip`."""
    found = roof_lines(segs(HIP_ROOF), BOX)
    assert counts(found) == (4, 0, 1)
    assert found.hint == "hip"


def test_l_shaped_hip_roof_has_a_valley() -> None:
    """Chữ L: góc lõm cho khe mái (valley), năm góc lồi cho hip, hai nóc nối các đầu trong."""
    found = roof_lines(segs(L_HIP_ROOF), BOX)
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
    found = roof_lines(segs([*RECT_EDGES, (0, 50, 200, 50)]), BOX)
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
    """Không đoạn nào, hay khung suy biến → không có gì, không ném lỗi."""
    assert counts(roof_lines(segs([]), BOX)) == (0, 0, 0)
    assert counts(roof_lines(segs(HIP_ROOF), (10.0, 10.0, 10.0, 90.0))) == (0, 0, 0)


def test_to_json_is_view_relative_and_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON lưu `machine.roofLines`: số đường, gợi ý, đường bằng chứng theo tỉ lệ khung hình (hip, valley rồi ridge),
    cắt ở trần số đường bằng chứng."""
    box = (0.0, 0.0, 200.0, 100.0)
    found = roof_lines(segs(HIP_ROOF), box)
    doc = found.to_json(box)
    assert {key: doc[key] for key in ("hint", "hips", "valleys", "ridges")} == {
        "hint": "hip",
        "hips": 4,
        "valleys": 0,
        "ridges": 1,
    }
    assert doc["lines"][0] == ["hip", 0.0, 0.0, 0.25, 0.5]
    assert doc["lines"][-1] == ["ridge", 0.25, 0.5, 0.75, 0.5]
    monkeypatch.setattr(module, "MAX_EVIDENCE", 2)
    assert len(found.to_json(box)["lines"]) == 2
    assert RoofLines((), (), ()).to_json(box) == {"hint": None, "hips": 0, "valleys": 0, "ridges": 0, "lines": []}


# ---------------------------------------------------------------- từ PDF thật
SIZE = (600.0, 400.0)


def pdf_ops(lines: list[Seg], dx: float) -> bytes:
    """Lệnh `m l S` cho các đoạn (toạ độ hiển thị, dời ngang `dx`), đổi sang gốc dưới-trái của PDF."""
    height = SIZE[1]
    return b"".join(
        b"%g %g m %g %g l S\n" % (x0 + dx, height - y0 - 50, x1 + dx, height - y1 - 50) for x0, y0, x1, y1 in lines
    )


def test_pdf_roof_lines_reads_the_view_crop_of_a_vector_page() -> None:
    """Mái bốn mái vẽ ở nửa phải trang: khung nửa phải ra gợi ý `hip`, khung nửa trái không có gì."""
    data = make_pdf(1, size=SIZE, ops=pdf_ops(HIP_ROOF, 350))
    right = pdf_roof_lines(data, 0, (0.5, 0.0, 0.5, 1.0))
    left = pdf_roof_lines(data, 0, (0.0, 0.0, 0.5, 1.0))
    assert right is not None
    assert left is not None
    assert (right["hint"], right["hips"], right["ridges"]) == ("hip", 4, 1)
    assert (left["hint"], left["hips"]) == (None, 0)


def test_pdf_roof_lines_skips_scanned_pages() -> None:
    """Trang quét (ảnh phủ trang) không có nét để đọc → `None`, không phải "đã nhìn mà không thấy"."""
    data = make_pdf(1, size=SIZE, ops=scan_ops(SIZE) + pdf_ops(HIP_ROOF, 350))
    assert pdf_roof_lines(data, 0, (0.0, 0.0, 1.0, 1.0)) is None
