"""Test đọc diện tích ghi trên bản vẽ và ghép với tên phòng ngay trên nó."""

import pytest

from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.vision.dimensions.areas import area_values, printed_areas


def _text(text: str, x: float, y: float, width: float = 100) -> TextPx:
    """Chữ cao 20 px, góc trên trái `(x, y)`."""
    return TextPx(text=text, box=BoxPx(x_min=x, y_min=y, x_max=x + width, y_max=y + 20), confidence=0.9, span_px=None)


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("S = 27,6 m²", [27.6]),
        ("S'= 15,3 m²", [15.3]),
        ("S26.4 m2", [26.4]),
        ("12 m² / 14 m²", [12.0, 14.0]),
        ("S =6,8 m", []),
        ("1250 m²", []),
        ("3600", []),
    ],
)
def test_area_values(text: str, values: list[float]) -> None:
    """Mọi số kèm m2/m²; số dài hơn ba chữ số hay thiếu bình phương không tính."""
    assert area_values(text) == values


def test_printed_areas_takes_the_nearest_line_below() -> None:
    """Dòng ngay dưới tên phòng thắng; dòng trên, dòng xa, dòng của phòng bên cạnh không tính."""
    texts = [
        _text("PHONG KHACH", 0, 100),
        _text("S = 27,6 m²", 10, 125, 80),
        _text("S = 9,9 m²", 10, 145, 80),
        _text("WC", 400, 100),
        _text("S = 5,0 m²", 400, 60),
        _text("BEP", 800, 100),
        _text("S = 8,0 m²", 960, 125),
    ]
    found = printed_areas(texts)
    assert found[0] == (27.6, texts[1].box)
    assert found[3] is None
    assert found[5] is None


@pytest.mark.parametrize(
    "note", ["(khach + an + hanh lang 50,5 m²)", "12 m² / 14 m²", "S = 0 m²", "5,2 m", "S = 172 m"]
)
def test_printed_areas_ignores_totals_and_unclear_notes(note: str) -> None:
    """Tổng nhiều phòng, hai số, số 0, số đo dài, OCR mất dấu phẩy → không phải diện tích của phòng."""
    assert printed_areas([_text("PHONG KHACH", 0, 100), _text(note, 0, 125)])[0] is None


@pytest.mark.parametrize("note", ["S = 18,6 m", "S = 18.6 m?", "S =18,6 ma", "s: 18,6 m²"])
def test_signed_note_survives_a_misread_unit(note: str) -> None:
    """Ký hiệu S đứng đầu thì số mũ đọc hỏng vẫn là diện tích."""
    assert printed_areas([_text("PHONG KHACH", 0, 100), _text(note, 0, 125)])[0] == (18.6, _text(note, 0, 125).box)


def test_vertical_name_does_not_reach_a_far_note() -> None:
    """Tên viết dọc cao 240 px không nhận dòng diện tích của phòng khác cách nó 190 px."""
    hall = TextPx(text="HANH LANG", box=BoxPx(x_min=100, y_min=0, x_max=126, y_max=240), confidence=0.9, span_px=None)
    assert printed_areas([hall, _text("S = 17,9 m²", 0, 430)])[0] is None


def _upright(text: str, x: float, y: float, height: float = 100) -> TextPx:
    """Chữ viết dọc rộng 20 px, góc trên trái `(x, y)`."""
    return TextPx(text=text, box=BoxPx(x_min=x, y_min=y, x_max=x + 20, y_max=y + height), confidence=0.9, span_px=None)


@pytest.mark.parametrize(
    ("note", "found"),
    [
        (_upright("5,2 m²", 125, 10, 70), True),
        (_upright("5,2 m²", 75, 10, 70), True),
        (_upright("5,2 m²", 200, 10, 70), False),
        (_upright("5,2 m²", 125, 160, 70), False),
        (_text("5,2 m²", 125, 40, 70), False),
    ],
    ids=["ben-phai", "ben-trai", "xa", "lech-doc", "so-nam-ngang"],
)
def test_vertical_name_takes_the_vertical_note_beside_it(note: TextPx, found: bool) -> None:
    """Tên ban công viết dọc, dòng diện tích cũng dọc nằm sát bên phải hay bên trái."""
    assert printed_areas([_upright("BAN CONG", 100, 0), note])[0] == ((5.2, note.box) if found else None)


def test_vertical_name_takes_the_nearest_of_two_notes() -> None:
    near, far = _upright("5,2 m²", 124, 10, 70), _upright("7,1 m²", 70, 10, 70)
    assert printed_areas([_upright("BAN CONG", 100, 0), far, near])[0] == (5.2, near.box)


def test_horizontal_name_ignores_a_vertical_note_beside_it() -> None:
    assert printed_areas([_text("BAN CONG", 0, 40), _upright("5,2 m²", 105, 10, 70)])[0] is None


def test_lost_comma_is_restored_only_on_a_sheet_of_decimals() -> None:
    """Số 248 là 24,8 khi mọi dòng khác có số lẻ; tờ có số tròn hai chữ số hay chỉ có số tròn thì để nguyên."""
    names = [_text("PHONG KHACH", 0, 100), _text("BEP", 400, 100)]
    lost = _text("S = 248 m²", 0, 125)
    for other, want in ((_text("S = 22,5 m²", 400, 125), 24.8), (_text("S = 22 m²", 400, 125), 248.0)):
        found = printed_areas([*names, lost, other])[0]
        assert found is not None
        assert found[0] == want
