"""Đối chiếu số đọc trên tờ mái với mặt đứng, mặt cắt (MAI-02, `marks`, `planes`): sửa cốt và dốc OCR đọc sai khi có
bằng chứng, và nêu điều chưa chắc khi không có."""

import math

import pytest

from packages.vision.roofs.marks import HouseMarks, house_marks, misread
from packages.vision.roofs.sheet import decode_page, roof_sheet
from packages.vision.roofs.tests.roof_drawing import FULL, RoofDrawing, gable
from packages.vision.roofs.tests.test_sheet import DOWN, LEFT, RIGHT, UP, check

RIDGE = round(3300 + 4500 * math.tan(math.radians(30)))
"""Cốt nóc của `gable`: mép 3.300, dốc 30°, nửa bề ngang 4,5 m."""


def read(page: RoofDrawing, marks: HouseMarks | None = None, sure: float = 0.99) -> list[dict[str, object]]:
    """Khối của trang, lớn trước, khi OCR tin mọi chữ ở mức `sure`."""
    texts = [(text, box, sure) for text, box in page.texts]
    out = roof_sheet(decode_page(page.png())[0], FULL, texts, marks or HouseMarks())["blocks"]
    assert isinstance(out, list)
    return sorted(out, key=lambda b: -(b["box"][2] - b["box"][0]) * (b["box"][3] - b["box"][1]))


def two_sided(
    *levels: tuple[str, tuple[float, float]], slopes: tuple[str, str] = ("i = 30°", "i = 30°")
) -> RoofDrawing:
    """Mái hai dốc 14 x 9 m như `gable`, tự chọn cốt `(chữ, chỗ)` và chữ dốc của hai mặt."""
    page = RoofDrawing()
    page.grid()
    page.tiles((500, 500, 14500, 5000), UP)
    page.tiles((500, 5000, 14500, 9500), DOWN)
    page.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    page.line((500, 5000), (14500, 5000))
    page.arrow((4000, 2500), UP, slopes[0])
    page.arrow((4000, 7500), DOWN, slopes[1])
    for text, at in levels:
        page.level(text, at)
    return page


def test_marks_need_two_readings_and_roof_words() -> None:
    """Cốt đọc hai lần trở lên mới tin; cốt âm, ±0 bỏ; độ dốc chỉ lấy ở dòng nói về mái."""
    texts = ["+6.900", "+6.900 sàn mái", "+3.600", "-0.450", "-0.450", "±0.000", "±0.000", "+12.3456", "+12.3456"]
    marks = house_marks([*texts, "Mái Thái ngói đen 22,5°", "góc quay 45°"])
    assert marks == HouseMarks((6900.0,), (22.5,))


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("4.900", 6.9, True),
        ("1.911", 11.911, True),
        ("6.0", 60.0, True),
        ("7", 70.0, True),
        ("4.900", 6.8, False),
        ("30", 41.0, False),
    ],
)
def test_misread_is_one_character(text: str, value: float, expected: bool) -> None:
    """Đổi một chữ số, mất chữ số hàng chục, hay thừa dấu chấm; hai chỗ khác nhau thì không."""
    assert misread(text, value, 0.05) is expected


def test_wrong_metre_digit_is_repaired_from_the_elevation() -> None:
    """Mép "+5.300" (thật 3.300): mặt đứng có cả cốt nóc và cốt mép đúng → khối về đúng chỗ, hết nghi ngờ."""
    page = two_sided(("+5.300 mép mái", (11000, 9500)))
    marks = HouseMarks((3300.0, float(RIDGE)), ())
    (block,) = read(page, marks, sure=0.8)
    check(page, block, (500, 500, 14500, 9500), {UP: (30, 3300), DOWN: (30, 3300)})
    assert block["doubts"] == []


@pytest.mark.parametrize(
    "marks",
    [HouseMarks(), HouseMarks((3300.0,), ()), HouseMarks((4400.0, 4400.0 + RIDGE - 3300), ())],
    ids=["none", "eave only", "two digits away"],
)
def test_wrong_level_without_proof_is_kept_and_doubted(marks: HouseMarks) -> None:
    """Không đủ hai cốt đối chứng, hay cốt đối chứng không phải một chữ số đọc sai → giữ số đọc được và nêu nghi ngờ."""
    (block,) = read(two_sided(("+5.300 mép mái", (11000, 9500))), marks, sure=0.8)
    assert block["sides"][0][3] == pytest.approx(5300, abs=40)  # type: ignore[index]
    assert block["doubts"] == ["level"]


def test_single_confident_level_and_matching_crest_are_not_doubted() -> None:
    """Một cốt OCR chắc là đủ; cốt đọc yếu mà nóc trùng mặt đứng, hay khớp cốt thứ hai trên tờ mái, cũng đủ."""
    alone = two_sided(("+3.300 mép mái", (11000, 9500)))
    assert read(alone)[0]["doubts"] == []
    assert read(alone, HouseMarks((float(RIDGE),), ()), sure=0.8)[0]["doubts"] == []
    assert read(gable(), sure=0.8)[0]["doubts"] == []


def test_missing_levels_come_from_the_elevation() -> None:
    """Tờ mái không ghi cốt: nóc và mép cùng có trên mặt đứng thì lấy; chỉ có cốt cao nhất và đỉnh tường thì đặt theo đó
    mà vẫn nghi ngờ; mặt đứng không có cốt nào hợp thì để `level` sai."""
    page = gable(levels=False)
    (sure,) = read(page, HouseMarks((3300.0, float(RIDGE)), ()))
    assert (sure["level"], sure["doubts"]) == (True, [])
    (guess,) = read(page, HouseMarks((3600.0, float(RIDGE)), ()))
    check(page, guess, (500, 500, 14500, 9500), {UP: (30, 3300), DOWN: (30, 3300)})
    assert guess["doubts"] == ["level"]
    (none,) = read(page, HouseMarks((900.0, float(RIDGE)), ()))
    assert (none["level"], none["doubts"]) == (False, ["level"])


@pytest.mark.parametrize(
    ("slope", "marks"),
    [("i = 3°", HouseMarks()), ("i = 3.0°", HouseMarks()), ("i = 14°", HouseMarks((), (30.0,)))],
    ids=["lost digit", "extra point", "written on the elevation"],
)
def test_misread_slope_is_repaired_from_two_levels(slope: str, marks: HouseMarks) -> None:
    """Chữ dốc mâu thuẫn với cốt nóc và cốt mép: lấy dốc tính từ hai cốt khi chữ ấy đúng là nó đọc sai một ký tự, hay
    khi mặt đứng ghi đúng dốc ấy."""
    levels = (("+3.300 mép mái", (11000.0, 500.0)), (f"+{RIDGE / 1000:.3f} đỉnh mái", (11000.0, 5000.0)))
    page = two_sided(*levels, slopes=(slope, ""))
    (block,) = read(page, marks)
    check(page, block, (500, 500, 14500, 9500), {UP: (30, 3300), DOWN: (30, 3300)})


def test_slope_that_fits_the_levels_or_has_no_explanation_is_kept() -> None:
    """Chữ dốc đúng thì giữ; chữ dốc lệch mà không phải đọc sai một ký tự của dốc tính từ cốt cũng giữ."""
    levels = (("+3.300 mép mái", (11000.0, 500.0)), (f"+{RIDGE / 1000:.3f} đỉnh mái", (11000.0, 5000.0)))
    for slope, degrees in (("i = 30°", 30), ("i = 14°", 14)):
        (block,) = read(two_sided(*levels, slopes=(slope, "")))
        assert {side[2] for side in block["sides"]} == {degrees}  # type: ignore[attr-defined]


def test_lone_slope_is_doubted_until_something_agrees() -> None:
    """Dốc đọc một lần và không chắc → nghi ngờ; chữ thứ hai, OCR chắc hay mặt đứng ghi cùng dốc → hết."""
    level = ("+3.300 mép mái", (11000.0, 9500.0))
    lone = two_sided(level, slopes=("i = 30°", ""))
    assert read(lone, HouseMarks((3300.0,), ()), sure=0.8)[0]["doubts"] == ["pitch"]
    assert "pitch" not in read(two_sided(level), sure=0.8)[0]["doubts"]  # type: ignore[operator]
    assert read(lone, HouseMarks((3300.0,), (30.0,)), sure=0.8)[0]["doubts"] == []


def _lopsided() -> RoofDrawing:
    """Mái lệch: nóc ở y = 3 m, mặt trên ngắn 2,5 m dốc 45°, mặt dưới dài 6,5 m không ghi dốc; chỉ có cốt mép dưới."""
    page = RoofDrawing()
    page.grid()
    page.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    page.line((500, 3000), (14500, 3000))
    page.tiles((500, 500, 14500, 3000), UP)
    page.tiles((500, 3000, 14500, 9500), DOWN)
    page.arrow((4000, 1800), UP, "i = 45°")
    page.arrow((4000, 7500), DOWN)
    page.level("+3.300 mép mái", (11000, 9500))
    return page


def test_unlabelled_side_of_a_lopsided_gable() -> None:
    """Mặt không ghi dốc của mái lệch: mặt đứng có cốt nóc 5.800 = mép + chiều cao mặt kia → hai mép ngang nhau."""
    page = _lopsided()
    (block,) = read(page, HouseMarks((5800.0,), ()))
    check(page, block, (500, 500, 14500, 9500), {UP: (45, 3300), DOWN: (math.degrees(math.atan(2.5 / 6.5)), 3300)})
    assert "pitch" in read(page)[0]["doubts"]  # type: ignore[operator]


def _pair(gap: float, *, joined: bool = False) -> RoofDrawing:
    """Hai mái hai dốc 5 x 9 m nóc dọc, chỉ mái trái ghi cốt; `gap` là khe giữa chúng (mm), `joined` = chung máng."""
    page = RoofDrawing()
    page.grid()
    second = 5500 + (0 if joined else gap)
    for x0 in (500.0, second):
        page.ring((x0, 500), (x0 + 5000, 500), (x0 + 5000, 9500), (x0, 9500))
        page.line((x0 + 2500, 500), (x0 + 2500, 9500))
        page.arrow((x0 + 700, 3000), LEFT, "i = 30°")
        page.arrow((x0 + 4300, 3000), RIGHT, "i = 30°")
    page.level("+3.300 mép mái", (500, 7000))
    return page


@pytest.mark.parametrize("joined", [True, False], ids=["shared valley", "mirrored twin"])
def test_roof_without_level_follows_its_neighbour(joined: bool) -> None:
    """Mái không ghi cốt: chung máng với mái đã có cốt, hay là bản sao của nó ở cánh kia → cùng cao độ."""
    page = _pair(3500, joined=joined)
    found = read(page)
    assert [block["level"] for block in found] == [True, True]
    for block in found:
        assert {round(side[3], -2) for side in block["sides"]} == {3300}  # type: ignore[attr-defined]
        assert block["doubts"] == []


def test_neighbour_of_a_doubtful_roof_is_doubtful() -> None:
    """Cao độ theo mái bên cạnh chắc bằng mái ấy."""
    assert [block["doubts"] for block in read(_pair(0, joined=True), sure=0.8)] == [["level"], ["level"]]


def test_garage_ridge_misspelt_caption_is_a_ridge() -> None:
    """ "nóc nhà xe" OCR đọc "nbc nha xe" vẫn là cốt nóc, không bị bỏ như cốt sân, nhà xe."""
    page = two_sided((f"+{RIDGE / 1000:.3f} nbc nha xe", (11000, 5000)))
    (block,) = read(page)
    check(page, block, (500, 500, 14500, 9500), {UP: (30, 3300), DOWN: (30, 3300)})
