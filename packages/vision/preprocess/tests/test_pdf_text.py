"""Lớp chữ của trang PDF vector (NHA-14): toạ độ khớp ảnh dựng, chuỗi giữ nguyên, trang không dùng được → `None`."""

import numpy as np
import pytest

from packages.ml_contracts.artifacts import TextPx
from packages.vision.preprocess import pdf_text
from packages.vision.preprocess.errors import VisionError
from packages.vision.preprocess.pdf import render_pdf_page
from packages.vision.preprocess.pdf_text import pdf_page_texts
from packages.vision.preprocess.tests import synthetic

_MAX_PIXELS = 2_000_000
_INK_LEVEL = 128


def _texts(ops: bytes) -> tuple[TextPx, ...] | None:
    """Chữ của trang A4 một trang `ops`, theo khung ảnh `render_pdf_page` dựng ở `_MAX_PIXELS`."""
    data = synthetic.make_pdf(1, ops=ops)
    image = render_pdf_page(data, 0, max_pixels=_MAX_PIXELS)
    return pdf_page_texts(data, 0, image.width_px, image.height_px)


def _ink_box(data: bytes) -> tuple[int, int, int, int]:
    """Hộp bao các điểm ảnh tối của trang một (`x0, y0, x1, y1`, loại trừ ở cạnh phải/dưới)."""
    gray = render_pdf_page(data, 0, max_pixels=_MAX_PIXELS).pixels.min(axis=2)
    ys, xs = np.nonzero(gray < _INK_LEVEL)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


@pytest.mark.parametrize(
    ("rotate", "size"),
    [(0, synthetic.A4_PT), (90, synthetic.A4_PT), (270, (1190.0, 842.0)), (0, (2384.0, 1684.0)), (180, (700.0, 500.0))],
)
def test_pdf_page_texts_box_matches_rendered_ink(rotate: int, size: tuple[float, float]) -> None:
    """Hộp chữ ôm đúng vết mực của chính chữ đó trên PNG cùng trang, cả khi trang xoay và khổ không phải A4.

    Hộp lấy theo phông (cao hơn nét chữ, có phần dưới dòng), nên phép kiểm là: mực nằm trong hộp (dung sai 2 px)
    và hộp không quá ba lần diện tích mực — xoay sai hay tỉ lệ sai đều làm hộp lệch khỏi mực.
    """
    data = synthetic.make_pdf(1, ops=b"BT /F2 40 Tf 150 300 Td (HHHH) Tj ET\n", rotate=rotate, size=size)
    image = render_pdf_page(data, 0, max_pixels=_MAX_PIXELS)
    texts = pdf_page_texts(data, 0, image.width_px, image.height_px)
    assert texts is not None
    (item,) = texts
    x0, y0, x1, y1 = _ink_box(data)
    box = item.box
    assert (item.text, item.confidence) == ("HHHH", 1.0)
    assert box.x_min - 2 <= x0
    assert box.y_min - 2 <= y0
    assert x1 <= box.x_max + 2
    assert y1 <= box.y_max + 2
    assert (box.x_max - box.x_min) * (box.y_max - box.y_min) <= 3 * (x1 - x0) * (y1 - y0)


def test_pdf_page_texts_keep_level_slope_and_feet_inch_strings() -> None:
    """Cốt, độ dốc, feet-inch ra đúng từng ký tự, mỗi đối tượng chữ một dòng — kể cả hai chuỗi sát nhau."""
    ops = (
        b"BT /F2 10 Tf 100 700 Td (i=2%) Tj ET\n"
        b"BT /F2 10 Tf 121 700 Td (+3.600) Tj ET\n"
        b"BT /F2 10 Tf 100 600 Td (10'-6\") Tj ET\n"
        b"BT /F2 10 Tf 0 1 -1 0 400 300 Tm (  3600  ) Tj ET\n"
        b"BT /F2 10 Tf 100 500 Td (C\\300 PH\\312) Tj ET\n"
        b"BT /F2 10 Tf 300 300 Td (   ) Tj ET\n"
    )
    texts = _texts(ops)
    assert texts is not None
    assert [t.text for t in texts] == ["i=2%", "+3.600", "10'-6\"", "3600", "CÀ PHÊ"]
    vertical = texts[3].box
    assert vertical.y_max - vertical.y_min > vertical.x_max - vertical.x_min


@pytest.mark.parametrize("ops", [b"", synthetic.PLAN_OPS, b"BT /F2 10 Tf 100 700 Td (   ) Tj ET\n"])
def test_pdf_page_texts_page_without_text_is_none(ops: bytes) -> None:
    """Trang trống, trang chỉ có nét, trang chỉ có khoảng trắng: không có lớp chữ → `None` (trang đi OCR)."""
    assert _texts(ops) is None


@pytest.mark.parametrize(
    "ops",
    [
        b"BT /F2 10 Tf 100 700 Td (Ma\\353t ba\\350ng) Tj ET\n",
        b"BT /F1 10 Tf 100 700 Td (Ma\\353t ba\\350ng) Tj ET\n",
        b"BT /F2 10 Tf 100 700 Td (PHO\\330NG NGU\\333) Tj ET\n",
        b"BT /F1 10 Tf 100 700 Td (\\201\\001\\201) Tj ET\n",
    ],
)
def test_pdf_page_texts_legacy_or_unmapped_text_is_none(ops: bytes) -> None:
    """Chữ mã 8-bit cũ (VNI ra `Maët baèng` qua WinAnsi, ra `Maºt baŁng` qua Standard) hay glyph không ánh xạ
    (mã Standard trống ra ký tự điều khiển) → `None`: lớp chữ rác không được thay chỗ OCR."""
    assert _texts(ops) is None


def test_pdf_page_texts_tolerates_a_rare_symbol() -> None:
    """Một ký hiệu lạ (`©` ở khung tên) giữa nhiều chữ sạch (dưới 1 %) không làm bỏ cả trang."""
    lines = b"".join(b"BT /F2 10 Tf 100 %d Td (3600 4200 3900) Tj ET\n" % (100 + 12 * i) for i in range(10))
    texts = _texts(lines + b"BT /F2 10 Tf 300 50 Td (\\251 CTY) Tj ET\n")
    assert texts is not None
    assert texts[-1].text == "© CTY"


def test_pdf_page_texts_drops_long_and_off_page_runs() -> None:
    """Dòng quá 64 ký tự (trần `TextPx`) và chữ nằm trọn ngoài trang bị bỏ; chữ chờm mép bị kẹp vào trang."""
    ops = (
        b"BT /F2 4 Tf 50 700 Td (" + b"A" * 65 + b") Tj ET\n"
        b"BT /F2 10 Tf -300 700 Td (NGOAI) Tj ET\n"
        b"BT /F2 10 Tf -10 600 Td (MEP) Tj ET\n"
    )
    texts = _texts(ops)
    assert texts is not None
    (edge,) = texts
    assert (edge.text, edge.box.x_min) == ("MEP", 0.0)


def test_pdf_page_texts_caps_runs_and_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tệp ác ý nhiều chữ: dừng ở trần số dòng (`MAX_TEXTS`) và trần số ký tự đọc (`_MAX_CHARS`, tính cả `\\r\\n`
    PDFium chèn giữa hai đối tượng: 6 ký tự = `L0` `\\r\\n` `L1`)."""
    ops = b"".join(b"BT /F2 10 Tf 100 %d Td (L%d) Tj ET\n" % (100 + 12 * i, i) for i in range(5))
    monkeypatch.setattr(pdf_text, "MAX_TEXTS", 3)
    texts = _texts(ops)
    assert texts is not None
    assert [t.text for t in texts] == ["L0", "L1", "L2"]
    monkeypatch.setattr(pdf_text, "_MAX_CHARS", 6)
    texts = _texts(ops)
    assert texts is not None
    assert [t.text for t in texts] == ["L0", "L1"]


def test_pdf_page_texts_errors_follow_render_path() -> None:
    """Không phải PDF → `FILE_TYPE_MISMATCH`; trang ngoài khoảng → `VALIDATION` (cùng mã với `render_pdf_page`)."""
    with pytest.raises(VisionError, match="FILE_TYPE_MISMATCH"):
        pdf_page_texts(b"not a pdf", 0, 10, 10)
    with pytest.raises(VisionError, match="VALIDATION"):
        pdf_page_texts(synthetic.make_pdf(1), 3, 10, 10)
