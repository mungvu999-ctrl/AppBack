"""Mã hình tách khỏi tên hình (NHA-13): mặt cắt `A-A`, `1-1`; mặt đứng theo trục `TRỤC 1-5`."""

import pytest

from packages.domain.drawing_set.view_code import view_code


@pytest.mark.parametrize(
    ("title", "code"),
    [
        ("MẶT CẮT A-A", "A-A"),
        ("Section B-B", "B-B"),
        ("mặt cắt a - a", "A-A"),
        ("MẶT CẮT NGANG  1 - 1", "1-1"),
        ("MẶT CẮT 12-12 TL 1:100", "12-12"),
        ("MẶT CẮT 2-2\nTL:1/100", "2-2"),
        ("MẶT CẮT C\N{EN DASH}C", "C-C"),
        ("mÆt c¾t 4-4", "4-4"),  # TCVN3
        ("MAËT CAÉT B-B", "B-B"),  # VNI
        ("MẶT ĐỨNG TRỤC 1-5", "TRỤC 1-5"),
        ("MẶT ĐỨNG TRỤC 3 - 1", "TRỤC 3-1"),
        ("MAËT ÑÖÙNG BEÂN TRUÏC 1-5   TÆ LEÄ : 1/75", "TRỤC 1-5"),
        ("mÆt ®øng trôc a - b", "TRỤC A-B"),
        ("MẶT ĐỨNG TRỤC  1 -1", "TRỤC 1-1"),  # trục trước cặp trùng: vẫn là mặt đứng theo trục
        ("GRID A-F ELEVATION", "TRỤC A-F"),
    ],
)
def test_view_code_reads_cut_and_axis_codes(title: str, code: str) -> None:
    """Cặp trùng nhau là mã mặt cắt; có từ trục đứng trước thì là khoảng trục (hai đầu được khác nhau)."""
    assert view_code(title) == code


@pytest.mark.parametrize(
    "title",
    [
        "",
        "MẶT ĐỨNG",
        "Front Elevation",
        "2_REAR ELEVATION",
        "MẶT ĐỨNG A-B",  # hai đầu khác nhau mà không có từ trục: không phải mã cắt
        "MẶT CẮT 1-2",
        "TỈ LỆ 1/50",
        "NGÀY 12-12-2020",  # ngày tháng: cặp dính tiếp dấu gạch
        "BẢN VẼ KT-01",
        "MẶT CẮT 123-123",  # quá hai chữ số
        "MẶT CẮT AB-AB",
        "MẶT CẮT A A",  # thiếu gạch nối
        "TRỤC 1",
        "MẶT ĐỨNG TRỤC",  # có từ trục mà không có cặp
        "TL 1-1",  # tỉ lệ, không phải mã cắt
        "MẶT ĐỨNG TỈ LỆ: 1-1",
        "MẶT ĐỨNG NGÀY 11-11",  # ngày ở cuối tên
        "MẶT ĐỨNG DATE 11-11",
        "A-B",
        "MẶT CẮT A\N{EN DASH}B",  # gạch dài nhưng hai đầu khác nhau
    ],
)
def test_view_code_rejects_titles_without_a_code(title: str) -> None:
    """Không đủ mẫu thì không có mã: nhận nhầm tệ hơn bỏ sót."""
    assert view_code(title) is None
