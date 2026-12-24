"""Đọc chữ mái (NHA-05b): độ dốc, vật liệu và chữ thoát nước từ hình mặt bằng mái và mặt cắt."""

import pytest

from packages.domain.drawing_set.roof_reading import MansardRead, OverhangRead, RoofReading, read_roof
from packages.domain.drawing_set.tests.test_proposal import _section, _Text


def _texts(*lines: str) -> list[_Text]:
    """Các dòng OCR giả, mỗi dòng một hộp."""
    return [_Text(line, (100, 100 + 40 * i, 300, 130 + 40 * i)) for i, line in enumerate(lines)]


def test_nothing_to_read() -> None:
    """Không hình mái, không mặt cắt: bản đọc rỗng."""
    assert read_roof({}, []) == RoofReading((), None, drains=False, roof_view_ids=())


def test_roof_plan_slope_carries_its_view() -> None:
    """Độ dốc ghi trên mặt bằng mái: nguồn `roofPlan`, kèm hình đọc ra; hình mái nào cũng được liệt kê."""
    reading = read_roof({"r0": _texts("MẶT BẰNG MÁI", "i=30%"), "r1": _texts("GHI CHÚ")}, [])
    (pitch,) = reading.pitches
    assert (pitch.source, pitch.view_ids, pitch.slope.text) == ("roofPlan", ("r0",), "i=30%")
    assert pitch.slope.rise_over_run == pytest.approx(0.3)
    assert reading.roof_view_ids == ("r0", "r1")


def test_section_slope_has_no_view() -> None:
    """Độ dốc trên mặt cắt: nguồn `section`, không có mã hình (mặt cắt chưa mang id)."""
    (pitch,) = read_roof({}, [_section(("6:12", 200.0), ("+3.300", 600.0))]).pitches
    assert (pitch.source, pitch.view_ids, pitch.slope.notation) == ("section", (), "in_12")


def test_sheet_number_below_the_lowest_level_is_not_a_slope() -> None:
    """ "12 / 12" ở khung tên (dưới cốt thấp nhất) là số tờ; cùng chữ đó trên mái vẫn là dốc 45°."""
    levels = (("+3.300", 600.0), ("-0.450", 900.0))
    assert read_roof({}, [_section(*levels, ("12 / 12", 1100.0))]).pitches == ()
    (pitch,) = read_roof({}, [_section(("12 / 12", 200.0), *levels)]).pitches
    assert pitch.slope.rise_over_run == pytest.approx(1.0)


def test_one_reading_per_source_roof_plan_first() -> None:
    """Mỗi nguồn một trị số, mặt bằng mái đứng trước mặt cắt."""
    reading = read_roof({"r0": _texts("30°")}, [_section(("35°", 200.0))])
    assert [(p.source, p.slope.text) for p in reading.pitches] == [("roofPlan", "30°"), ("section", "35°")]


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("i = 30°", "i = 49°", "i = 30°"), "i = 30°"),  # hồi nhà 49° chỉ ghi một lần
        (("i = 30°", "i = 49°"), "i = 49°"),  # hoà số lần: dốc nhất
        (("i = 72°", "i = 72°", "i = 2%"), None),  # Mansard: không lấy dốc thoát nước thay, để người duyệt chọn
        (("i = 72°", "i = 30°"), "i = 30°"),  # mặt Mansard không phải độ dốc mái
        (("i = 2%", "i = 2%", "i = 3°"), "i = 2%"),  # chỉ có dốc thoát nước: cũng lấy trị số ghi nhiều nhất
        (("i = 72°",), None),
    ],
)
def test_main_roof_slope_is_the_one_written_most(lines: tuple[str, ...], expected: str | None) -> None:
    """Mỗi mặt mái mang một nhãn, nên trị số lặp nhiều nhất là của mái chính; trên 60° bị bỏ."""
    pitches = read_roof({"r0": _texts(*lines)}, []).pitches
    assert [pitch.slope.text for pitch in pitches] == ([] if expected is None else [expected])


def test_roof_slope_beats_repeated_drain_falls() -> None:
    """Mái dốc có sê nô ghi `i=2%` nhiều lần: vẫn lấy độ dốc mái."""
    (pitch,) = read_roof({"r0": _texts("i=2%", "i=45%", "i=2%")}, []).pitches
    assert pitch.slope.text == "i=45%"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("MÁI BTCT", "i = 2%", "i = 10%"), "i = 2%"),  # 10 % là mái nhựa che sân phơi
        (("MAI BTCT", "MAI BTCT", "i = 10%"), None),  # dốc thoát nước OCR sót: mái bằng theo mặc định
        (("MÁI BTCT", "i = 10%", "i = 10%"), "i = 10%"),  # hai mặt mái tôn cạnh một ô văng bê tông
        (("MÁI BTCT", "i = 2%", "i = 30°"), "i = 30°"),  # mái ngói cạnh mái bằng
        (("i = 2%", "i = 10%"), "i = 10%"),
    ],
)
def test_light_canopy_does_not_pitch_a_concrete_roof(lines: tuple[str, ...], expected: str | None) -> None:
    """Tờ mái ghi mái chính là mái bê tông: dốc nhẹ của mái che không thành độ dốc nhà."""
    pitches = read_roof({"r0": _texts(*lines)}, []).pitches
    assert [pitch.slope.text for pitch in pitches] == ([] if expected is None else [expected])


def test_roof_note_carries_the_pitch() -> None:
    """Ghi chú có từ mái kèm số độ là độ dốc mái (OCR sót nhãn `i = 25°`); nhiều trị số thì lấy cái dốc nhất."""
    (pitch,) = read_roof({"r0": _texts("MAI HIEN NGOI TRUOC, DOC 25°")}, []).pitches
    assert (pitch.source, pitch.slope.text, pitch.slope.notation) == ("roofPlan", "25°", "degree")
    (steep,) = read_roof({}, [_section(("Mái ngói dốc 25°, sê nô i = 2%", 200.0))]).pitches
    assert (steep.source, steep.slope.text) == ("section", "25°")


@pytest.mark.parametrize(
    "line",
    [
        "polycarbonate, dốc 2% ra trước",
        "RAM DỐC 10%",
        "MÁI NGÓI, DỐC 1:12",
        "MÁI ĐUA 90°",
        "MÁI NGÓI XÁM ĐEN",
        "MÁI BTCT, GÓC 135°",
        "MÁI NGÓI CHỊU NHIỆT 60°C",
        "MÁI DỐC 125%",
    ],
)
def test_note_without_a_roof_slope_is_not_a_pitch(line: str) -> None:
    """Ghi chú không có từ mái, tỉ số `a:b` của ram, góc từ 85° hay ghi chú không có trị số: không phải độ dốc mái."""
    assert read_roof({"r0": _texts(line)}, []).pitches == ()


def test_clear_reading_beats_an_ambiguous_one() -> None:
    """Dạng `a:b` nhập nhằng chỉ được dùng khi nguồn đó không có trị số nào rõ, kể cả khi nó dốc hơn."""
    (pitch,) = read_roof({"r0": _texts("1:1", "i=30%")}, []).pitches
    assert (pitch.slope.text, pitch.slope.ambiguous) == ("i=30%", False)
    (alone,) = read_roof({"r0": _texts("1:2")}, []).pitches
    assert alone.slope.ambiguous


@pytest.mark.parametrize(
    ("line", "material"),
    [
        ("MÁI LỢP NGÓI", "tile"),
        ("ROOF TILES", "tile"),
        ("MÁI TÔN", "metal"),
        ("LỢP TÔN LẠNH", "metal"),
        ("METAL ROOFING", "metal"),
        ("ASPHALT SHINGLES", "shingle"),
    ],
)
def test_material_keywords(line: str, material: str) -> None:
    """Ba vật liệu mái đọc bằng từ khoá, không phân biệt hoa thường và dấu."""
    found = read_roof({"r0": _texts(line)}, []).material
    assert found is not None
    assert (found.material, found.source, found.view_ids) == (material, "roofPlan", ("r0",))


def test_material_from_a_section_and_none_without_keywords() -> None:
    """Mặt cắt cũng cho vật liệu (nguồn `section`); chữ không có từ khoá thì không có vật liệu."""
    found = read_roof({}, [_section(("MÁI NGÓI", 100.0))]).material
    assert found is not None
    assert (found.material, found.source, found.view_ids) == ("tile", "section", ())
    assert read_roof({"r0": _texts("CERAMIC TILE", "TỒN KHO", "+3.300")}, []).material is None
    assert read_roof({"r0": _texts("CERAMIC TILE ROOFTOP", "METAL ROOFTOP UNIT")}, []).material is None


@pytest.mark.parametrize("line", ["SÊ NÔ", "T.O. PARAPET", "ROOF DRAIN", "SCUPPER"])
def test_drain_words(line: str) -> None:
    """Chữ sê nô, parapet, drain, scupper trên hình mái hoặc mặt cắt: mái bằng có thoát nước."""
    assert read_roof({"r0": _texts(line)}, []).drains
    assert read_roof({}, [_section((line, 100.0))]).drains
    assert not read_roof({"r0": _texts("MẶT BẰNG MÁI")}, []).drains


def test_ambiguous_ratio_on_a_section_is_ignored() -> None:
    """`1:2`, `1:5` trên mặt cắt thường là tỉ lệ của chi tiết: không lấy làm độ dốc; trên hình mái thì vẫn lấy."""
    assert read_roof({}, [_section(("1:2", 100.0), ("1:5", 200.0))]).pitches == ()
    assert [p.slope.text for p in read_roof({"r0": _texts("1:2")}, [_section(("1:2", 100.0))]).pitches] == ["1:2"]


@pytest.mark.parametrize(
    ("line", "mm"),
    [
        ("+7.000, đua 900 tmen con-sơn gỗ", 900),  # OCR thật, mái Pháp can04
        ("Đua 1000, trần gỗ dưới mái đua", 1000),
        ("vươn mái 600 mm", 600),
        ("TẤM MÁI ĐUA +7.500 DÀY 300", None),  # cốt của tấm mái phẳng, không phải độ vươn
        ("MÁI ĐUA", None),
        ("đua 50", None),  # ngoài dải
        ("đua 9000", None),
        ("đua 1.000,5", None),  # số thập phân, không phải mm
    ],
)
def test_overhang_written_on_the_roof_plan(line: str, mm: int | None) -> None:
    """Độ vươn ghi bằng chữ ("đua 900") trên mặt bằng mái: số mm trong dải, nguồn `roofPlan`, kèm hình (NO-996)."""
    found = read_roof({"r0": _texts("MẶT BẰNG MÁI", line)}, []).overhang
    assert found == (None if mm is None else OverhangRead(mm, "roofPlan", ("r0",)))


def test_first_overhang_wins_and_sections_read_too() -> None:
    """Mặt bằng mái đọc trước mặt cắt; mặt cắt một mình cũng cho độ vươn (nguồn `section`, không mã hình)."""
    both = read_roof({"r0": _texts("đua 900")}, [_section(("ĐUA 1200", 200.0), ("+3.300", 600.0))])
    assert both.overhang == OverhangRead(900, "roofPlan", ("r0",))
    alone = read_roof({}, [_section(("ĐUA 1200", 200.0), ("+3.300", 600.0))])
    assert alone.overhang == OverhangRead(1200, "section", ())


def test_overhang_in_the_sheet_notes_outside_the_roof_view() -> None:
    """ "đua 900" ở cột ghi chú của tờ mái (ngoài khung hình): đọc từ chữ cả tờ, nguồn `roofPlan`, mã hình mái; chữ
    trong khung hình vẫn thắng; tờ không ghi gì thì không có độ vươn (NO-996)."""
    sheet = {"r0": _texts("GHI CHÚ", "+7.000, đua 900 tmen con-sơn gỗ")}
    assert read_roof({"r0": _texts("MẶT BẰNG MÁI")}, [], sheet).overhang == OverhangRead(900, "roofPlan", ("r0",))
    inside = read_roof({"r0": _texts("đua 600")}, [], sheet).overhang
    assert inside == OverhangRead(600, "roofPlan", ("r0",))
    assert read_roof({"r0": _texts("MẶT BẰNG MÁI")}, [], {"r0": _texts("GHI CHÚ")}).overhang is None


def test_mansard_word_and_its_steep_face() -> None:
    """Chữ "Mansard" (NO-995): nguồn đầu tiên ghi chữ; độ dốc sườn là dốc lớn nhất trong (60°, 85°) của mọi nguồn,
    không có thì `None`; dốc mái chính vẫn bỏ sườn 72° (và không lấy 2% thay); chữ trên tờ mái cũng tính; dốc 72° mà
    không chữ → không phải Mansard."""
    levels = ("+3.300", 600.0)
    found = read_roof({"r0": _texts("i = 72°", "i = 2%")}, [_section(("chân mái Mansard", 200.0), levels)])
    assert found.mansard is not None
    assert (found.mansard.pitch_deg, found.mansard.source, found.mansard.view_ids) == (72.0, "section", ())
    assert found.mansard.pitch_from == ("roofPlan", ("r0",))  # nhãn dốc mang nguồn của chính nó, không của chữ
    assert found.mansard.upper is not None
    assert found.mansard.upper.slope.text == "i = 2%"  # dốc phần trên (NO-999): mái bằng trên đỉnh
    assert found.pitches == ()  # nguồn chỉ có sườn Mansard và dốc thoát nước: không có dốc mái chính
    steep_only = read_roof({}, [_section(("chan mai Mansard", 200.0), ("i = 88°", 100.0), levels)])
    assert steep_only.mansard == MansardRead(None, "section", ())
    sheet = read_roof({"r0": _texts("MẶT BẰNG MÁI")}, [], {"r0": _texts("Mái Mansard BTCT dán ngói")})
    assert sheet.mansard == MansardRead(None, "roofPlan", ("r0",))
    assert read_roof({"r0": _texts("i = 72°")}, []).mansard is None


@pytest.mark.parametrize(
    ("label", "deg"),
    [
        ("=72*", 72.0),
        ("1= 72", 72.0),
        ("i = 72", 72.0),
        ("= 72.5°", 72.0),
        ("= 45", None),
        ("= 88", None),
        ("72", None),
    ],
)
def test_garbled_steep_label_of_a_mansard(label: str, deg: float | None) -> None:
    """Nhãn sườn `i = 72°` OCR đọc méo (NO-998, can03: "=72*", "1= 72"): còn dấu "=" và hai chữ số trong (60°, 85°)
    thì là dốc sườn; số trần hay ngoài dải thì không. Không có chữ Mansard thì nhãn méo không nói gì."""
    found = read_roof({"r0": _texts(label, "chân mái Mansard")}, []).mansard
    assert found == MansardRead(deg, "roofPlan", ("r0",), pitch_from=None if deg is None else ("roofPlan", ("r0",)))
    assert read_roof({"r0": _texts(label)}, []).mansard is None
