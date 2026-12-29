"""K-32a PR(3): đề xuất cho từng hình của bộ hồ sơ — ghép K-14, tên hình, tầng của cả bộ, khung tên K-65.

Ca thật: 11 hình của bộ DM-457 (chữ OCR + đáp án loại trong `data/page_kind/views.json`, dữ liệu của K-14) ghép
lên MỘT tờ, mỗi hình một khung; cộng ca tổng hợp cho từng luật (ngưỡng 0,8, không chữ, bìa, khung nhỏ, khung tên).
"""

import json
from functools import cache
from pathlib import Path
from typing import Any, Final

import pytest

from packages.domain.drawing_set import HouseView, classify_page
from packages.domain.drawing_set.building import propose_building, unit_system
from packages.domain.drawing_set.set_analysis import (
    NOT_PLAN_SURE,
    VIEW_MIN_AREA,
    VIEWS_MAX,
    PageReading,
    Text,
    ViewGuess,
    assign_texts,
    guess_views,
    solve_set,
)

_DATA: Final = Path(__file__).parent / "data" / "page_kind" / "views.json"
GAP: Final = 200


@cache
def _set(prefix: str) -> list[dict[str, Any]]:
    """Các hình thật của một bộ DM- (theo thứ tự id)."""
    doc = json.loads(_DATA.read_text(encoding="utf-8"))
    return [v for v in doc["views"] if v["id"].startswith(prefix)]


def _texts(view: dict[str, Any], dx: float = 0.0) -> list[Text]:
    """Chữ OCR của một hình, dời ngang `dx` px."""
    return [Text(r[0], (r[1] + dx, r[2], r[3] + dx, r[4])) for r in view["texts"]]


def _sheet(views: list[dict[str, Any]]) -> PageReading:
    """Ghép các hình thành một hàng ngang trên một tờ, mỗi hình một khung (độ chắc 0,9)."""
    boxes, texts, x = [], [], 0.0
    for view in views:
        width, height = view["size"]
        boxes.append(((x, 0.0, x + width, float(height)), 0.9))
        texts += _texts(view, x)
        x += width + GAP
    return PageReading((int(x), max(v["size"][1] for v in views)), boxes, texts)


def line(text: str, box: tuple[float, float, float, float]) -> Text:
    """Một dòng chữ tổng hợp."""
    return Text(text, box)


def plan_page(title: str, size: tuple[int, int] = (2000, 1200)) -> PageReading:
    """Trang một hình có tên lớn ở giữa dưới (kiểu tên hình dưới bản vẽ) và vài nhãn phòng."""
    width, height = size
    rooms = [line(f"P{i}", (200 + 150 * i, 300, 260 + 150 * i, 330)) for i in range(6)]
    title_line = line(title, (width * 0.3, height * 0.85, width * 0.7, height * 0.92))
    return PageReading(size, (), [*rooms, title_line])


# ---------------------------------------------------------------- ca thật
def test_real_sheet_matches_page_classifier_view_by_view() -> None:
    """Mỗi hình trên tờ ghép ra đúng loại và độ tin `classify_page` cho hình đó đứng riêng (chữ đúng khung)."""
    views = _set("DM-457")
    guesses = guess_views([_sheet(views)])
    assert len(guesses) == len(views)
    for view, guess in zip(views, guesses, strict=True):
        alone = classify_page(_texts(view), tuple(view["size"]))
        assert (guess.kind, guess.kind_confidence) == (alone.kind, alone.confidence), view["id"]
        assert guess.machine["cues"] == list(alone.cues)


def test_real_sheet_kinds_and_storeys() -> None:
    """DM-457 trên một tờ: 6/6 mặt bằng ra mặt bằng, 5/5 mặt cắt/mặt đứng ra hình đứng (ba mặt cắt không bong bóng
    trục ra mặt đứng — như K-14 chỉ chữ); ba mặt bằng tầng khác nhau được đề xuất ba số tầng khác nhau."""
    views = _set("DM-457")
    guesses = guess_views([_sheet(views)])
    for view, guess in zip(views, guesses, strict=True):
        expected = {"plan"} if view["kind"] == "plan" else {"section", "elevation"}
        assert guess.kind in expected, view["id"]
    storeys = [g.storey_no for g in guesses if g.kind == "plan"]
    assert all(s is not None for s in storeys[:3])
    assert len({s for s in storeys if s is not None}) >= 3
    assert all(g.storey_no is None for g in guesses if g.kind != "plan")


def test_crop_is_page_ratio_and_ordered() -> None:
    """Khung ra theo tỉ lệ trang (x, y, rộng, cao) trong [0, 1], theo thứ tự đầu vào, `page` trỏ trang."""
    views = _set("DM-445")[:2]
    page = _sheet(views)
    first, second = guess_views([page, page])[:2]
    width = page.size[0]
    assert first.page == 0
    assert second.page == 0
    assert first.crop == pytest.approx((0.0, 0.0, views[0]["size"][0] / width, 1.0))
    assert second.crop[0] == pytest.approx((views[0]["size"][0] + GAP) / width)


# ---------------------------------------------------------------- luật
def test_no_text_view_is_other_with_no_text_question() -> None:
    """Hình không chữ (hay trang chưa đọc) → "other", 0, `NO_TEXT`, không tên, không tầng."""
    for page in (PageReading((800, 600)), PageReading((800, 600), read=False)):
        (guess,) = guess_views([page])
        assert (guess.kind, guess.kind_confidence, guess.title_text, guess.storey_no) == ("other", 0.0, None, None)
        assert guess.machine["questions"] == ["NO_TEXT"]
        assert guess.crop == (0.0, 0.0, 1.0, 1.0)


def test_unread_page_has_no_title_block() -> None:
    """Trang chưa đọc (`read=False`) không tìm khung tên; trang đã đọc có khoá `titleBlock` (rỗng khi không có)."""
    (unread,) = guess_views([PageReading((800, 600), read=False)])
    assert unread.machine["read"] is False
    assert unread.machine["titleBlock"] == {}


def test_title_block_lands_in_machine() -> None:
    """Khung tên K-65 đọc từ chữ CẢ trang (kể cả chữ ngoài khung hình) vào `machine.titleBlock` của mọi hình."""
    page = plan_page("MẶT BẰNG TẦNG 1")
    owner = [line("CHỦ ĐẦU TƯ:", (1600, 1000, 1700, 1020)), line("ÔNG NGUYỄN VĂN AN", (1710, 1000, 1900, 1020))]
    (guess,) = guess_views([PageReading(page.size, (), [*page.texts, *owner])])
    assert guess.machine["titleBlock"]["owner"]["value"] == "ÔNG NGUYỄN VĂN AN"


def _strip_page(strip: list[tuple[float, float, float, float]], *captions: str) -> PageReading:
    """Tờ 2000x1200: mặt bằng tầng 1 bên trái, các khung `strip` ở cột khung tên bên phải, mang các dòng `captions`."""
    texts = [line("MẶT BẰNG TẦNG 1", (500, 1100, 900, 1150)), line("PHÒNG KHÁCH", (500, 500, 620, 520))]
    x, y = strip[0][0] + 20, strip[0][1] + 20
    texts += [line(text, (x, y + 40 * i, x + 200, y + 40 * i + 20)) for i, text in enumerate(captions)]
    return PageReading((2000, 1200), [((0, 0, 1550, 1200), 0.9), *((box, 0.9) for box in strip)], texts)


_CAPTIONS: Final = ("±0.000", "CHỦ ĐẦU TƯ", "HẠNG MỤC", "TỶ LỆ", "TÊN BẢN VẼ", "MẶT BẰNG TẦNG 1")
_COLUMN: Final = [(1560.0, 0.0, 1990.0, 800.0), (1562.0, 800.0, 1990.0, 1000.0), (1560.0, 1000.0, 1988.0, 1200.0)]


@pytest.mark.parametrize("strip", [_COLUMN, _COLUMN[:1]])
def test_title_block_column_is_not_a_view(strip: list[tuple[float, float, float, float]]) -> None:
    """Cột khung tên, tách làm mấy khung cũng vậy, không thành mặt bằng thứ hai của tầng 1."""
    (guess,) = guess_views([_strip_page(strip, *_CAPTIONS)])
    assert (guess.kind, guess.storey_no, guess.machine["questions"]) == ("plan", 1, [])
    assert guess.machine["titleBlock"] == {}  # vẫn đọc khung tên từ chữ cả trang, ở đây không ô nào có giá trị


def test_title_block_row_at_the_bottom_is_not_a_view() -> None:
    """Dải khung tên nằm ngang ở đáy tờ cũng bị bỏ."""
    texts = [line("MẶT BẰNG TẦNG 1", (500, 900, 900, 950))]
    texts += [line(text, (100 + 300 * i, 1100, 280 + 300 * i, 1120)) for i, text in enumerate(_CAPTIONS)]
    row = [((0.0, 1040.0, 900.0, 1200.0), 0.9), ((900.0, 1040.0, 2000.0, 1200.0), 0.9)]
    assert len(guess_views([PageReading((2000, 1200), [((0, 0, 2000, 1030), 0.9), *row], texts)])) == 1


@pytest.mark.parametrize(
    ("box", "captions"),
    [
        ((1560.0, 0.0, 1990.0, 1200.0), ("MẶT CẮT A-A", "TỶ LỆ", "+3.600")),  # hình vẽ hẹp ở mép, một nhãn
        ((900.0, 0.0, 1300.0, 1200.0), _CAPTIONS),  # nằm giữa tờ, không phải cột mép
        ((1300.0, 0.0, 1990.0, 1200.0), _CAPTIONS),  # rộng hơn 30 % tờ: hình vẽ liền khung tên
    ],
)
def test_other_views_beside_the_plan_are_kept(
    box: tuple[float, float, float, float], captions: tuple[str, ...]
) -> None:
    """Chỉ cột hẹp ở mép có nhiều nhãn khung tên mới bị bỏ; hình vẽ khác giữ nguyên."""
    page = _strip_page([box], *captions)
    others = [((0.0, 0.0, 850.0, 1200.0), 0.9), ((1320.0, 0.0, 1990.0, 1200.0), 0.9)] if box[0] == 900.0 else []
    boxes = [*others, (box, 0.9)] if others else page.boxes
    assert len(guess_views([PageReading(page.size, boxes, page.texts)])) == len(boxes)


def test_plan_titles_give_storeys() -> None:
    """Ba trang "MẶT BẰNG TẦNG 1/2/3" → mặt bằng, tầng 1/2/3; tên hình lên `titleText`."""
    pages = [plan_page(f"MẶT BẰNG TẦNG {n}") for n in (1, 2, 3)]
    guesses = guess_views(pages)
    assert [g.kind for g in guesses] == ["plan"] * 3
    assert [g.storey_no for g in guesses] == [1, 2, 3]
    assert all(g.storey_confidence is not None for g in guesses)
    assert guesses[1].title_text == "MẶT BẰNG TẦNG 2"
    assert [g.page for g in guesses] == [0, 1, 2]


def _bordered_page(drawn: str, named: str, main_width: int = 1500) -> PageReading:
    """Tờ 2000x1200: hình chính bên trái có nhãn `drawn`, khung tên bên phải có ô "TÊN BẢN VẼ" ghi `named` canh giữa."""
    texts = [line(drawn, (700, 900, 900, 925)), line("+3.600", (1300, 500, 1370, 520))]
    texts += [line("TEN BAN VE", (1510, 1000, 1590, 1020)), line(named, (1700, 1030, 1850, 1060))]
    return PageReading((2000, 1200), [((0, 0, main_width, 1200), 0.9), ((1500, 0, 2000, 1200), 0.9)], texts)


@pytest.mark.parametrize(
    ("drawn", "named", "kind", "title"),
    [
        ("san tang 1", "MATCATB-B", "section", "MAT CAT B-B"),
        ("san tang 1", "MAT DU'NG CHiNH", "elevation", "MAT DUNG CHINH"),
        ("MAT CAT A-A", "MAT DUNG DONG", "section", "MAT CAT A-A"),
        ("san tang 1", "GHI CHU", "plan", "san tang 1"),
    ],
)
def test_main_view_without_heading_takes_title_block_name(drawn: str, named: str, kind: str, title: str) -> None:
    """Hình chính chỉ có nhãn cốt "sàn tầng 1" lấy tên ở khung tên (kể cả chữ OCR dính); có tên thật, hay khung tên
    không nêu loại hình, thì giữ tên của hình."""
    main = guess_views([_bordered_page(drawn, named)])[0]
    assert (main.kind, main.title_text) == (kind, title)


def test_small_view_keeps_its_own_title() -> None:
    """Hình dưới nửa trang (tờ nhiều hình) không lấy tên chung của khung tên."""
    assert guess_views([_bordered_page("san tang 1", "MAT CAT B-B", main_width=950)])[0].title_text == "san tang 1"


def test_view_code_lands_in_machine_only_when_the_title_has_one() -> None:
    """NHA-13: mã hình của tên (`A-A`, `TRỤC 1-5`) vào `machine.viewCode`; tên không có mã thì không có khoá."""
    cut, axis, plain = guess_views(
        [plan_page("MẶT CẮT A - A"), plan_page("MẶT ĐỨNG TRỤC 1-5"), plan_page("MẶT BẰNG TẦNG 1")]
    )
    assert (cut.machine["viewCode"], axis.machine["viewCode"]) == ("A-A", "TRỤC 1-5")
    assert "viewCode" not in plain.machine


def test_solve_set_returns_house_floors_of_plans_only() -> None:
    """`solve_set` trả đúng đề xuất của `guess_views`, kèm đề xuất cả nhà chỉ cho hình máy xếp mặt bằng."""
    pages = [plan_page("MẶT BẰNG TẦNG 1"), PageReading((800, 600)), plan_page("MẶT BẰNG TẦNG 2")]
    guesses, floors, _ = solve_set(pages)
    assert guesses == guess_views(pages)
    assert sorted(floors) == [0, 2]
    assert [floors[i].storey_no for i in (0, 2)] == [1, 2]
    assert solve_set([PageReading((800, 600))])[1] == {}


def test_solve_set_decides_units_once_for_the_whole_set() -> None:
    """NO-702: hệ đơn vị đếm một lần trên chữ mọi hình (cả trang ghi chú feet-inch không phải mặt bằng) và trả ra để
    lưu; `propose_building` nhận đúng số đó thì ra cùng hệ với màn loại hình dù chữ mặt bằng chỉ có cốt mét."""
    feet = ("10'-6\"", "8'-0\"", "12'-4\"")
    notes = PageReading(
        (2000, 1200), (), [line(text, (200, 200 + 60 * i, 400, 240 + 60 * i)) for i, text in enumerate(feet)]
    )
    pages = [_levelled_plan("MẶT BẰNG TẦNG 1", "±0.000"), notes]
    _, floors, units = solve_set(pages)
    assert units == (1, 3)
    plan = HouseView("v0", tuple(pages[0].texts), pages[0].size, 0)
    assert propose_building([plan]).unit_system.value == "metric"  # đếm riêng mặt bằng: lệch màn loại hình
    assert propose_building([plan], units=units).unit_system.value == unit_system(units)[0].value == "imperial"
    assert floors[0].storey_no == 1


def _levelled_plan(title: str, mark: str) -> PageReading:
    """Trang mặt bằng có tên tầng và một cốt sàn."""
    page = plan_page(title)
    return PageReading(page.size, (), [*page.texts, line(mark, (1500, 500, 1620, 530))])


def _side_page(title: str, levels: int = 4) -> PageReading:
    """Trang mặt cắt/mặt đứng: `levels` cốt thẳng hàng dọc (cốt cao hơn nằm cao hơn trên trang) và tên hình."""
    marks = [("±0.000", 1000.0), ("+3.300", 670.0), ("+6.600", 340.0), ("+9.900", 10.0)][:levels]
    texts = [line(text, (1500, y - 15, 1620, y + 15)) for text, y in marks]
    return PageReading((2000, 1200), (), [*texts, line(title, (600, 1100, 1400, 1180))])


@pytest.mark.parametrize(
    ("kind", "confidence", "level_source", "top_height_source"),
    [
        ("section", NOT_PLAN_SURE, "plan+section", "section"),
        ("section", NOT_PLAN_SURE - 0.01, "plan", "default"),
        ("elevation", 1.0, "plan", "default"),
        ("roof", 1.0, "plan", "default"),
    ],
)
def test_sure_sections_feed_the_level_ladder(
    kind: str, confidence: float, level_source: str, top_height_source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NHA-04: mặt cắt máy xếp chắc (>= 0,8) tự vào thang cốt của cả bộ, không cần người đánh dấu — cốt thành hai
    nguồn, tầng trên cùng hết chiều cao mặc định. Dưới ngưỡng, hay loại hình khác (kể cả mặt đứng: số kích thước
    trên mặt đứng bị đọc thành cốt, NO-572), thì như cũ."""
    from packages.domain.drawing_set import set_analysis
    from packages.domain.drawing_set.page_kind import PageKindResult

    def classify(texts: Any, size: Any, **kwargs: Any) -> PageKindResult:
        """Trang có tên "HÌNH BÊN" nhận loại và độ tin của ca thử; trang khác phân loại thật."""
        if any(t.text == "HÌNH BÊN" for t in texts):
            return PageKindResult(kind, confidence, "TITLE_ONLY", ())  # type: ignore[arg-type]
        return classify_page(texts, size, **kwargs)

    monkeypatch.setattr(set_analysis, "classify_page", classify)
    plans = [_levelled_plan("MẶT BẰNG TẦNG 1", "±0.000"), _levelled_plan("MẶT BẰNG TẦNG 2", "+3.300")]
    _, floors, _ = solve_set([*plans, _side_page("HÌNH BÊN"), _side_page("HÌNH BÊN")])
    assert [floors[i].elevation_mm for i in (0, 1)] == [0, 3300]
    assert [floors[i].elevation_source for i in (0, 1)] == [level_source] * 2
    assert floors[1].height_source == top_height_source


@pytest.mark.parametrize(("levels", "source"), [(3, "plan+section"), (2, "plan")])
def test_auto_section_needs_three_levels(levels: int, source: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mặt cắt máy tự chọn chỉ vào thang khi đọc được từ ba cốt: đường khớp qua hai cốt không loại được số đọc nhầm."""
    from packages.domain.drawing_set import set_analysis
    from packages.domain.drawing_set.page_kind import PageKindResult

    def classify(texts: Any, size: Any, **kwargs: Any) -> PageKindResult:
        """Trang "HÌNH BÊN" là mặt cắt chắc; trang khác phân loại thật."""
        if any(t.text == "HÌNH BÊN" for t in texts):
            return PageKindResult("section", 1.0, "TITLE_ONLY", ())
        return classify_page(texts, size, **kwargs)

    monkeypatch.setattr(set_analysis, "classify_page", classify)
    plans = [_levelled_plan("MẶT BẰNG TẦNG 1", "±0.000"), _levelled_plan("MẶT BẰNG TẦNG 2", "+3.300")]
    _, floors, _ = solve_set([*plans, _side_page("HÌNH BÊN", levels), _side_page("HÌNH BÊN", levels)])
    assert [floors[i].elevation_source for i in (0, 1)] == [source] * 2


def test_plan_without_storey_in_title_is_asked() -> None:
    """Mặt bằng mà tên không nói tầng ("MẶT BẰNG BỐ TRÍ NỘI THẤT"): tầng chỉ là đoán (<= 0,7) và hỏi `STOREY_UNSURE`."""
    (guess,) = guess_views([plan_page("MẶT BẰNG BỐ TRÍ NỘI THẤT")])
    assert guess.kind == "plan"
    assert guess.storey_confidence is not None
    assert guess.storey_confidence <= 0.7
    assert "STOREY_UNSURE" in guess.machine["questions"]


def test_title_naming_many_storeys_is_asked_with_the_reason() -> None:
    """NO-1182: "MẶT BẰNG TẦNG 2-4" hỏi `STOREY_UNSURE` và lưu `manyStoreys`; tên một tầng thì không có khoá."""
    one, many = guess_views([plan_page("MẶT BẰNG TẦNG 1"), plan_page("MẶT BẰNG TẦNG 2-4")])
    assert "STOREY_UNSURE" in many.machine["questions"]
    assert many.machine["manyStoreys"] is True
    assert "manyStoreys" not in one.machine


@pytest.mark.parametrize("context", [[], [plan_page("MẶT BẰNG TẦNG 1")]], ids=["unsure", "conflict"])
def test_title_block_naming_many_storeys_is_asked_with_the_reason(context: list[PageReading]) -> None:
    """NO-1182: tên "TẦNG 2-4" chỉ có ở khung tên, ngoài khung hình: vẫn hỏi kèm lý do, cả khi tầng đang bất đồng."""
    pages = [*context, _bordered_page("san tang 2", "MẶT BẰNG TẦNG 2-4")]
    many = next(guess for guess in guess_views(pages) if guess.page == len(context))
    assert (many.kind, many.title_text) == ("plan", "MAT BANG TANG 2-4")
    assert many.machine["questions"].count("STOREY_UNSURE") == 1
    assert many.machine["manyStoreys"] is True
    assert many.storey_confidence is not None
    assert many.storey_confidence <= 0.7


def test_duplicate_storey_asks_conflict_once() -> None:
    """Hai mặt bằng cùng tên tầng: câu hỏi tầng thêm vào, mã không lặp; `storeyQuestions` giữ câu hỏi gốc."""
    guesses = guess_views([plan_page("MẶT BẰNG TẦNG 2"), plan_page("MẶT BẰNG TẦNG 2")])
    for guess in guesses:
        questions = guess.machine["questions"]
        assert len(questions) == len(set(questions))
        assert set(questions) <= {"STOREY_UNSURE", "STOREY_CONFLICT", "NOT_A_PLAN"}
        assert "storeyQuestions" in guess.machine


@pytest.mark.parametrize(
    ("confidence", "asked"),
    [(NOT_PLAN_SURE, False), (NOT_PLAN_SURE - 0.01, True)],
)
def test_not_plan_threshold(confidence: float, asked: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Khác mặt bằng ở đúng 0,8 → không hỏi; dưới 0,8 → `NOT_A_PLAN` (ngưỡng K-14 khuyến nghị)."""
    from packages.domain.drawing_set import set_analysis
    from packages.domain.drawing_set.page_kind import PageKindResult

    monkeypatch.setattr(
        set_analysis, "classify_page", lambda *a, **k: PageKindResult("section", confidence, "TITLE_ONLY", ())
    )
    (guess,) = guess_views([plan_page("MẶT CẮT A-A")])
    assert guess.kind == "section"
    assert guess.storey_no is None
    assert (guess.machine["questions"] == ["NOT_A_PLAN"]) is asked


def test_cover_is_other_on_the_wire() -> None:
    """Trang mục lục: K-14 nói `cover` (giữ trong `machine.kind`), dây chỉ có "other" — và hỏi (0,75 < 0,8)."""
    texts = [line("DANH MỤC BẢN VẼ", (800, 100, 1200, 160)), line("KT-01 MẶT BẰNG", (800, 300, 1100, 330))]
    (guess,) = guess_views([PageReading((2000, 1200), (), texts)])
    assert guess.kind == "other"
    assert guess.machine["kind"] == "cover"
    assert guess.machine["questions"] == ["NOT_A_PLAN"]


def test_small_boxes_fall_back_to_whole_page() -> None:
    """Khung < 1 % trang bị bỏ (N59 không lưu lại được); không còn khung nào → một khung cả trang, độ chắc 0."""
    tiny = ((0.0, 0.0, 10.0, 10.0), 0.9)
    (guess,) = guess_views([PageReading((1000, 1000), [tiny])])
    assert guess.crop == (0.0, 0.0, 1.0, 1.0)
    assert guess.machine["split"] == {"score": 0.0}
    assert VIEW_MIN_AREA == 0.01


def test_set_over_views_max_collapses_the_most_split_page() -> None:
    """QA-08: tờ phối cảnh bị tách 49 khung làm cả bộ vượt trần N59 → tờ tách nhiều nhất về một hình cả trang."""

    def strips(count: int) -> PageReading:
        """Một tờ 1000x1000 tách thành `count` dải dọc, mỗi dải đủ 1 % trang."""
        width = 1000 / count
        return PageReading((1000, 1000), [((i * width, 0.0, (i + 1) * width, 1000.0), 0.9) for i in range(count)])

    guesses = guess_views([strips(3), strips(49), strips(20)])
    per_page = [sum(1 for g in guesses if g.page == page) for page in range(3)]
    assert per_page == [3, 1, 20]
    assert len(guesses) <= VIEWS_MAX == 60
    whole = next(g for g in guesses if g.page == 1)
    assert whole.crop == (0.0, 0.0, 1.0, 1.0)
    assert whole.machine["split"] == {"score": 0.0}
    assert len(guess_views([strips(30), strips(30)])) == 60  # vừa đúng trần thì giữ nguyên


def test_box_outside_page_is_clamped() -> None:
    """Khung vượt trang (đầu vào không tin) bị kẹp về [0, 1]."""
    (guess,) = guess_views([PageReading((100, 100), [((-50.0, -50.0, 150.0, 80.0), 0.5)])])
    assert guess.crop == (0.0, 0.0, 1.0, 0.8)


def test_assign_texts_smallest_box_wins_and_outside_dropped() -> None:
    """Chữ về khung nhỏ nhất chứa tâm nó, toạ độ dời về góc khung; chữ ngoài mọi khung bị bỏ."""
    outer, inner = (0.0, 0.0, 100.0, 100.0), (50.0, 50.0, 90.0, 90.0)
    texts = [line("A", (10, 10, 20, 20)), line("B", (60, 60, 70, 70)), line("C", (200, 200, 210, 210))]
    got = assign_texts([outer, inner], texts)
    assert [t.text for t in got[0]] == ["A"]
    assert [(t.text, t.box) for t in got[1]] == [("B", (10.0, 10.0, 20.0, 20.0))]


def test_empty_input() -> None:
    """Không trang nào → không hình nào."""
    assert guess_views([]) == []


def test_view_guess_defaults() -> None:
    """Đề xuất mặc định không có tầng và `machine` rỗng."""
    guess = ViewGuess(0, (0.0, 0.0, 1.0, 1.0), "other", 0.0)
    assert guess.storey_no is None
    assert guess.machine == {}


def test_imperial_set_does_not_read_thousands_as_levels() -> None:
    """NHA-17: bảng số `1,200`…`4,800` xếp dọc trên mặt bằng Mỹ không là cốt cho loại hình hay số tầng: đề xuất y như
    khi bảng vắng mặt. Bộ hệ mét (không chữ feet-inch) vẫn đọc chúng là cốt như trước."""
    page = plan_page("FIRST FLOOR PLAN")
    column = [line(f"{n},{n * 2 % 10}00", (1700, 100 + 250 * n, 1800, 130 + 250 * n)) for n in range(1, 5)]
    feet = line("10'-6\"", (900, 500, 1000, 530))

    def guessed(*extra: Text) -> list[ViewGuess]:
        """Đề xuất cho trang mặt bằng kèm các dòng chữ thêm."""
        return guess_views([PageReading(page.size, (), [*page.texts, *extra])])

    assert guessed(feet, *column) == guessed(feet)
    assert guessed(*column) != guessed()
