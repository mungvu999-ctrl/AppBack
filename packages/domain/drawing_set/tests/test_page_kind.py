"""K-14: phân loại trang bản vẽ. Ca thật từ bộ DM- (chữ OCR + bong bóng trục) và ca tổng hợp cho từng dấu hiệu."""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

import pytest

from packages.domain.drawing_set import PageGeometry, PageKindResult, PickedTitle, classify_page

_DATA: Final = Path(__file__).parent / "data" / "page_kind" / "views.json"
SIZE: Final = (2000.0, 1200.0)
_HIGH: Final = 0.9  # ngưỡng cảnh báo `PAGE_NOT_PLAN` của K-14


@dataclass(frozen=True)
class Ocr:
    """Dòng OCR giả: đủ ba thuộc tính của `OcrText`."""

    text: str
    box: tuple[float, float, float, float]
    confidence: float = 1.0


def line(text: str, x0: float = 100, y0: float = 100, x1: float = 160, y1: float = 130) -> Ocr:
    """Dòng OCR giả theo thứ tự hộp (x0, y0, x1, y1)."""
    return Ocr(text, (x0, y0, x1, y1))


def filler(n: int) -> list[Ocr]:
    """`n` dòng chữ nhỏ không mang nghĩa, rải đều để đủ số chữ."""
    return [
        line(f"P{i}", 50 + 30 * (i % 60), 50 + 40 * (i // 60), 80 + 30 * (i % 60), 70 + 40 * (i // 60))
        for i in range(n)
    ]


def stack(*values: str) -> list[Ocr]:
    """Các cốt xếp thành cột dọc (đúng kiểu mặt cắt)."""
    return [line(v, 1800, 100 + 220 * i, 1860, 130 + 220 * i) for i, v in enumerate(values)]


# ---------------------------------------------------------------- ca thật
class _Text:
    """Một dòng chữ OCR theo `OcrText`."""

    def __init__(self, row: list[Any]) -> None:
        self.text, self.box, self.confidence = row[0], (row[1], row[2], row[3], row[4]), 1.0


@cache
def _views() -> dict[str, dict[str, Any]]:
    doc = json.loads(_DATA.read_text(encoding="utf-8"))
    return {v["id"]: v for v in doc["views"]}


def _classify(view_id: str, *, geometry: bool) -> PageKindResult:
    v = _views()[view_id]
    geo = PageGeometry(bubbles=[tuple(b) for b in v["bubbles"]]) if geometry else None
    return classify_page([_Text(r) for r in v["texts"]], (v["size"][0], v["size"][1]), geo)


def _collapse(kind: str) -> str:
    return "plan" if kind in ("roof", "site", "detail") else kind  # đáp án gọi mái/khu đất bản Việt là mặt bằng


@pytest.mark.parametrize(("geometry", "min_rate"), [(False, 0.85), (True, 0.97)])
def test_real_views_accuracy_and_no_silent_error(geometry: bool, min_rate: float) -> None:
    """Loại đúng >= 85 % (chỉ chữ) / 97 % (thêm bong bóng) trên 34 hình thật; không hình nào sai mà độ tin >= 0,9.

    Bộ nhỏ này nhặt gồm các ca khó của DM-457 (chữ ghi chú bị chọn làm tên, mặt cắt không bong bóng), nên chỉ chữ
    thấp hơn số 97,2 % của cả 142 hình (`changes/K-14.md`).
    """
    views = _views()
    right = 0
    for vid, v in views.items():
        got = _classify(vid, geometry=geometry)
        kind = _collapse(got.kind)
        right += kind == v["kind"]
        assert not (got.confidence >= _HIGH and kind != v["kind"]), (vid, got)
        if v["kind"] == "plan":
            assert not (got.confidence >= _HIGH and got.kind in ("section", "elevation", "site")), (vid, got)
    assert right >= min_rate * len(views), (right, len(views))


@pytest.mark.parametrize(
    ("vid", "reason"),
    [
        ("DM-457__f08_section", "TITLE_OVERRIDDEN_BY_LEVELS"),
        ("DM-457__f09_section", "CONTENT_ONLY"),
        ("DM-457__f10_section", "CONTENT_ONLY"),
    ],
)
def test_untitled_section_with_level_stack_is_not_a_plan(vid: str, reason: str) -> None:
    """Mặt cắt không tên. f08: "SIKA FLOOR" bị chọn làm tên (FLOOR -> mặt bằng) nhưng chồng cốt đứng thắng.

    f09, f10: ghi chú "mau vang sang" từng bị sửa thành tên giả "MAT BANG SANG"; nay không có tên, chồng cốt tự quyết.
    """
    for geometry in (False, True):
        got = _classify(vid, geometry=geometry)
        assert got.kind in ("section", "elevation")
        assert got.reason == reason
        assert got.confidence < 0.7


def test_roof_plan_with_scattered_levels_keeps_its_title() -> None:
    """Mặt bằng mái ghi cốt nóc, mép mái rải theo vị trí mái (không theo chiều cao): vẫn là mái, đủ chắc để làm
    nguồn mái (>= 0,8). Cốt xếp đúng chiều cao dưới tên "mái" thì vẫn là hình đứng như cũ."""
    title = line("MAT BANG MAI", 800, 1000, 1200, 1040)
    marks = [
        line("+3.450", 600, 150, 660, 180),
        line("+9.866", 900, 420, 960, 450),
        line("+6.900", 1100, 760, 1160, 790),
        line("+2.550", 500, 900, 560, 930),
    ]
    got = classify_page([title, *filler(30), *marks], SIZE)
    assert (got.kind, got.confidence, got.reason) == ("roof", 0.85, "TITLE_WEAK_AGREE")
    stacked = classify_page([title, *filler(30), *stack("+9.866", "+6.900", "+3.450", "+0.000")], SIZE)
    assert (stacked.kind, stacked.reason) == ("elevation", "TITLE_OVERRIDDEN_BY_LEVELS")


def test_titled_section_with_level_stack_is_confident() -> None:
    """Có tên "MẶT CẮT" và chồng cốt cao: mặt cắt, độ tin 0,92 (đủ để cảnh báo)."""
    got = classify_page(
        [line("MAT CAT A-A", 800, 1000, 1100, 1040), *filler(8), *stack("+0.000", "+3.600", "+7.200", "+10.800")], SIZE
    )
    assert (got.kind, got.confidence, got.reason) == ("section", 0.92, "TITLE_AND_CONTENT_AGREE")
    assert "CONTENT:LEVELS_VERTICAL" in got.cues


# ---------------------------------------------------------------- tên hình
@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("MẶT BẰNG TẦNG 2", "plan"),
        ("MAËT CAÉT B - B", "section"),  # VNI
        ("mÆt ®øng trôc 1-5", "elevation"),  # TCVN3
        ("MẶT BẰNG MÁI", "roof"),
        ("MẶT BẰNG KHU ĐẤT", "site"),
        ("CHI TIẾT CẦU THANG", "detail"),
        ("PHỐI CẢNH 3D", "other"),
        ("NORTH ELEVATION", "elevation"),
    ],
)
def test_title_decides_kind_without_content(title: str, kind: str) -> None:
    """Chỉ có tên: loại theo tên, độ tin 0,8 (hoặc thấp hơn nếu chỉ khung tên)."""
    got = classify_page([line(title, 800, 1000, 1200, 1040), *filler(10)], SIZE)
    assert got.kind == kind
    assert got.confidence == 0.8
    assert got.reason == "TITLE_ONLY"


def test_title_conflict_keeps_title_but_drops_confidence() -> None:
    """Tên "MẶT CẮT" nhưng lưới trục hai chiều: giữ loại theo tên, độ tin 0,55 (không cảnh báo)."""
    grid = PageGeometry(bubbles=[(100.0 + 450 * i, 100.0 + 300 * j) for i in range(4) for j in range(3)])
    got = classify_page([line("MAT CAT A-A", 800, 1000, 1100, 1040), *filler(8)], SIZE, grid)
    assert (got.kind, got.confidence, got.reason) == ("section", 0.55, "TITLE_CONTENT_CONFLICT")


def test_weak_agreement_and_plan_grid_agreement() -> None:
    """Tên mặt bằng + nhiều chữ: 0,85; thêm lưới trục hai chiều: 0,92; thêm phòng/ô mở: 0,92."""
    title = line("MAT BANG TANG 1", 800, 1000, 1200, 1040)
    assert classify_page([title, *filler(30)], SIZE).confidence == 0.85
    grid = PageGeometry(bubbles=[(100.0 + 450 * i, 100.0 + 300 * j) for i in range(4) for j in range(3)])
    assert classify_page([title, *filler(5)], SIZE, grid).confidence == 0.92
    rooms = PageGeometry(n_rooms=5, n_openings=7, n_walls=40)
    got = classify_page([title, *filler(5)], SIZE, rooms)
    assert (got.kind, got.confidence, "CONTENT:OBJECTS_5R_7O" in got.cues) == ("plan", 0.92, True)


def test_weak_title_source_caps_confidence() -> None:
    """Tên chỉ đọc ra từ khung tên (0,7) hay hai nguồn lệch (0,6): độ tin không vượt độ tin của tên."""
    picked = PickedTitle("MAT CAT A-A", "title_block", 0.7)
    got = classify_page([*filler(8), *stack("+0.000", "+3.600", "+7.200")], SIZE, picked=picked)
    assert (got.kind, got.confidence) == ("section", 0.7)


def test_given_title_skips_ocr_pick() -> None:
    """`picked` truyền vào được dùng, không chọn lại từ chữ."""
    got = classify_page(filler(30), SIZE, picked=PickedTitle("MAT DUNG CHINH", "under_drawing", 0.8))
    assert got.kind == "elevation"


# ---------------------------------------------------------------- dấu hiệu nội dung, không tên
def test_content_only_confidence_never_reaches_alert_threshold() -> None:
    """Không tên hình: mọi kết luận từ nội dung <= 0,75 (bìa), còn lại <= 0,65."""
    cases = [
        classify_page(filler(40), SIZE, PageGeometry(n_rooms=4, n_openings=6)),
        classify_page([*filler(8), *stack("+0.000", "+3.600", "+7.200")], SIZE),
        classify_page(filler(40), SIZE),
        classify_page(filler(1), SIZE),
        classify_page(filler(10), SIZE),
    ]
    assert all(r.confidence < 0.7 for r in cases)


def test_content_only_plan_from_objects_and_many_texts() -> None:
    strong = classify_page(filler(5), SIZE, PageGeometry(n_rooms=3))
    assert (strong.kind, strong.confidence, strong.reason) == ("plan", 0.65, "CONTENT_ONLY")
    weak = classify_page(filler(40), SIZE)
    assert (weak.kind, weak.confidence) == ("plan", 0.5)
    stairs = classify_page(filler(5), SIZE, PageGeometry(n_stairs=1))
    assert (stairs.kind, stairs.confidence) == ("plan", 0.5)


def test_content_only_vertical_guess() -> None:
    """Chồng cốt: hình đứng, nghiêng về mặt đứng; có hàng bong bóng trục thì nghiêng về mặt cắt."""
    texts = [*filler(8), *stack("+0.000", "+3.600", "+7.200")]
    assert classify_page(texts, SIZE).kind == "elevation"
    row = PageGeometry(bubbles=[(100.0 + 300 * i, 600.0) for i in range(5)])
    got = classify_page(texts, SIZE, row)
    assert (got.kind, got.confidence) == ("section", 0.45)
    only_row = classify_page(filler(10), SIZE, row)
    assert (only_row.kind, only_row.confidence) == ("section", 0.3)


def test_empty_and_nothing() -> None:
    """Trang không chữ: gần trống -> đứng yếu 0,3; vài chữ không dấu hiệu -> `other` 0,1."""
    assert classify_page([], SIZE).confidence == 0.3
    got = classify_page(filler(10), SIZE)
    assert (got.kind, got.confidence, got.reason) == ("other", 0.1, "NO_TITLE_NO_CONTENT")


def test_perspective_by_low_axis_share() -> None:
    """Không tên, nét theo trục thấp, không dấu hiệu mặt bằng: phối cảnh -> `other`; có vật thể mặt bằng thì không."""
    geo = PageGeometry(axis_share=0.3)
    got = classify_page(filler(30), SIZE, geo)
    assert (got.kind, got.reason) == ("other", "LOW_AXIS_SHARE")
    plan = classify_page(filler(30), SIZE, PageGeometry(axis_share=0.3, n_rooms=4))
    assert plan.kind == "plan"
    assert classify_page(filler(30), SIZE, PageGeometry(axis_share=0.9)).kind == "plan"


# ---------------------------------------------------------------- bìa
@pytest.mark.parametrize("words", ["MỤC LỤC", "DANH MỤC BẢN VẼ", "TRANG BÌA", "BÌA", "DRAWING LIST", "COVER SHEET"])
def test_cover_words(words: str) -> None:
    got = classify_page([line(words, 700, 100, 1300, 160), *filler(10)], SIZE)
    assert (got.kind, got.confidence, got.reason) == ("cover", 0.75, "COVER_WORDS")


def test_cover_does_not_override_confirmed_title_or_crowded_page() -> None:
    """Tên được khung tên xác nhận thì thắng; trang đông chữ như bản vẽ thật không phải bìa dù có chữ "mục lục"."""
    confirmed = PickedTitle("MAT BANG TANG 1", "under_drawing", 0.9)
    assert classify_page([line("DANH MUC BAN VE"), *filler(10)], SIZE, picked=confirmed).kind == "plan"
    assert classify_page([line("MUC LUC"), *filler(80)], SIZE).kind != "cover"


def sheets(n: int, prefix: str = "KT-") -> list[Ocr]:
    """`n` dòng số tờ xếp dọc như cột đầu của bảng danh mục."""
    return [line(f"{prefix}{i:02d}", 200, 300 + 40 * i, 260, 325 + 40 * i) for i in range(1, n + 1)]


def test_drawing_index_table_is_cover_however_long() -> None:
    """NO-1015: bìa can07 (82 dòng) lấy "MAT BANG TANG 2" trong bảng danh mục làm tên và thành mặt bằng tầng 2."""
    picked = PickedTitle("MAT BANG TANG 2", "title_block", 0.6)
    got = classify_page([*sheets(13), *filler(70)], SIZE, picked=picked)
    assert (got.kind, got.confidence, got.reason) == ("cover", 0.75, "COVER_WORDS")
    assert classify_page([*sheets(6), *filler(70)], SIZE, picked=picked).kind == "cover"


def test_real_plan_is_not_taken_for_a_drawing_index() -> None:
    """Vài số tờ tham chiếu, nhiều ký hiệu cửa hai chữ số, hay tên đã được khung tên xác nhận: vẫn là mặt bằng."""
    picked = PickedTitle("MAT BANG TANG 2", "title_block", 0.6)
    assert classify_page([*sheets(5), *filler(70)], SIZE, picked=picked).kind == "plan"
    assert classify_page([*sheets(12, "D"), *filler(70)], SIZE, picked=picked).kind == "plan"
    assert classify_page([*sheets(1) * 9, *filler(70)], SIZE, picked=picked).kind == "plan"
    confirmed = PickedTitle("MAT BANG TANG 2", "under_drawing", 0.9)
    assert classify_page([*sheets(5), *filler(70)], SIZE, picked=confirmed).kind == "plan"


def test_drawing_index_beats_a_title_its_own_header_confirmed() -> None:
    """Đầu cột "TÊN BẢN VẼ" của bảng danh mục từng tự xác nhận "MẶT BẰNG TẦNG 1": bìa vẫn là bìa."""
    confirmed = PickedTitle("MAT BANG TANG 1", "under_drawing", 0.9)
    assert classify_page([*sheets(10), *filler(70)], SIZE, picked=confirmed).kind == "cover"
    spread = [
        line(f"KT-{i:02d}", 300 * i, 300, 300 * i + 60, 325) for i in range(1, 11)
    ]  # số tờ chi tiết rải trên hình
    assert classify_page([*spread, *filler(70)], SIZE, picked=confirmed).kind == "plan"
    # NO-1122: khung tên chưa xác nhận tên thì số tờ rải trên hình vẫn không phải bảng danh mục
    unconfirmed = PickedTitle("MAT BANG TANG 1", "title_block", 0.6)
    assert classify_page([*spread, *filler(70)], SIZE, picked=unconfirmed).kind == "plan"


@pytest.mark.parametrize("row", ["{0} KT-{0:02d} MAT BANG", "{0:02d}. KC-{0:02d} CHI TIET", "{0} | KT {0:02d}"])
def test_drawing_index_rows_may_start_with_a_row_number(row: str) -> None:
    """OCR gộp cột số thứ tự vào dòng ("1 KT-01 MAT BANG…"): vẫn là bìa; cùng chữ ấy rải trên hình thì không."""
    unconfirmed = PickedTitle("MAT BANG TANG 1", "title_block", 0.6)
    table = [line(row.format(i), 200, 300 + 40 * i, 700, 325 + 40 * i) for i in range(1, 13)]
    assert classify_page([*table, *filler(70)], SIZE, picked=unconfirmed).kind == "cover"
    spread = [line(row.format(i), 200 * i, 300, 200 * i + 150, 325) for i in range(1, 13)]
    assert classify_page([*spread, *filler(70)], SIZE, picked=unconfirmed).kind == "plan"


def schedule(sizes: int, *extra: str) -> list[Ocr]:
    """Tờ bảng thống kê cửa: tên bảng, `sizes` ô kích thước, và chữ thêm."""
    cells = [line(f"{900 + 100 * i} x 2200", 700, 300 + 40 * i, 860, 325 + 40 * i) for i in range(sizes)]
    return [line("BANG THONG KE CU'A"), *cells, *(line(t) for t in extra), *filler(30)]


def test_door_schedule_header_is_not_a_floor() -> None:
    """Đầu cột "T3 | TUM | SL" của bảng thống kê cửa từng thành mặt bằng tum, đẩy tờ tum thật ra ngoài (anh16)."""
    header = PickedTitle("T3 TUM SL", "under_drawing", 0.8)
    got = classify_page(schedule(6), SIZE, picked=header)
    assert (got.kind, got.reason) == ("other", "SCHEDULE_TABLE")
    # mặt bằng có kèm bảng thống kê: tên có từ loại hình, hay có chuỗi kích thước, hay bảng quá ngắn thì giữ nguyên
    assert classify_page(schedule(6), SIZE, picked=PickedTitle("MAT BANG TUM", "under_drawing", 0.8)).kind == "plan"
    storey = PickedTitle("TANG 1", "under_drawing", 0.8)
    assert classify_page(schedule(6, "4000", "3600", "1200", "900"), SIZE, picked=storey).kind == "plan"
    assert classify_page(schedule(3), SIZE, picked=header).kind == "plan"


def test_schedule_with_width_and_height_columns_is_not_a_floor() -> None:
    """Dòng "Cửa sổ tum" của bảng có cột rộng, cột cao riêng từng thành tầng 5 trống trên mái (moi6)."""
    row = PickedTitle("Cira so tum", "under_drawing", 0.8)
    heads = [line("RONG (mm)", 700, 300, 800, 325), line("CAO (mm)", 900, 300, 1000, 325)]
    cells = [line(str(700 + 100 * i), x, 340 + 40 * i, x + 60, 365 + 40 * i) for i in range(5) for x in (720, 920)]
    table = [*schedule(0), *heads, *cells]
    assert classify_page(table, SIZE, picked=row).reason == "SCHEDULE_TABLE"
    note = PickedTitle("1. Số lượng đếm từ mặt bằng các tầng.", "under_drawing", 0.8)
    assert classify_page(table, SIZE, picked=note).reason == "SCHEDULE_TABLE"
    # bảng nằm cạnh mặt bằng: có tên hình, hay có chuỗi kích thước ngoài bảng; bảng thiếu một cột thì không đủ chứng cứ
    plan = PickedTitle("MAT BANG TUM", "under_drawing", 0.8)
    assert classify_page([*table, line("MAT BANG TUM")], SIZE, picked=plan).kind == "plan"
    chain = [line("3600", 1200 + 90 * i, 900, 1260 + 90 * i, 925) for i in range(6)]
    assert classify_page([*table, *chain], SIZE, picked=row).kind == "plan"
    assert classify_page([*schedule(0), heads[0], *cells], SIZE, picked=row).kind == "plan"


# ---------------------------------------------------------------- cốt không đủ làm dấu hiệu đứng
def test_floor_plan_with_room_and_balcony_levels_keeps_its_title() -> None:
    """Cốt phòng, WC, ban công của một sàn cộng ±0.000 của bảng ký hiệu: hai sàn, vẫn là mặt bằng (KIEM-8-CAN căn 3)."""
    title = line("MAT BANG TANG 2", 800, 1000, 1200, 1040)
    got = classify_page([title, *filler(30), *stack("±0.000", "+3.900", "+3.880", "+3.800")], SIZE)
    assert (got.kind, got.confidence, got.reason) == ("plan", 0.85, "TITLE_WEAK_AGREE")


@pytest.mark.parametrize(
    "values",
    [("±0.000", "±0.000", "±0.000", "-0.050"), ("+0.000", "+0.450", "+0.900"), ("+0.000", "+3.600")],
)
def test_scattered_or_close_levels_are_not_vertical(values: tuple[str, ...]) -> None:
    """Mặt bằng có vài dấu cốt gần nhau (hoặc chỉ hai cốt) không bị coi là mặt cắt."""
    texts = [*filler(30), *stack(*values)]
    got = classify_page(texts, SIZE)
    assert got.kind == "plan"
    assert "CONTENT:LEVELS_VERTICAL" not in got.cues
