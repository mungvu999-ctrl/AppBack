"""Lớp chữ của trang PDF vector (NHA-14): toạ độ khớp ảnh dựng, chuỗi giữ nguyên, trang không dùng được → `None`."""

import unicodedata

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


_CROP = (100.0, 100.0, 600.0, 800.0)


@pytest.mark.parametrize(
    ("rotate", "size", "crop"),
    [
        (0, synthetic.A4_PT, None),
        (90, synthetic.A4_PT, None),
        (270, (1190.0, 842.0), None),
        (0, (2384.0, 1684.0), None),
        (180, (700.0, 500.0), None),
        (0, synthetic.A4_PT, _CROP),
        (90, synthetic.A4_PT, _CROP),
    ],
)
def test_pdf_page_texts_box_matches_rendered_ink(
    rotate: int, size: tuple[float, float], crop: tuple[float, float, float, float] | None
) -> None:
    """Hộp chữ ôm đúng vết mực của chính chữ đó trên PNG cùng trang, cả khi trang xoay, khổ không phải A4, và
    `/CropBox` có gốc khác 0 (một mình hay cùng `/Rotate 90`).

    Hộp lấy theo phông (cao hơn nét chữ, có phần dưới dòng), nên phép kiểm là: mực nằm trong hộp (dung sai 2 px)
    và hộp không quá ba lần diện tích mực — xoay sai, tỉ lệ sai hay quên gốc CropBox đều làm hộp lệch khỏi mực.
    """
    ops = b"BT /F2 40 Tf 150 300 Td (HHHH) Tj ET\n"
    data = synthetic.make_pdf(1, ops=ops, rotate=rotate, size=size, crop=crop)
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


_CLEAN_LINES = b"".join(b"BT /F2 10 Tf 100 %d Td (3600 4200 3900) Tj ET\n" % (100 + 12 * i) for i in range(40))


@pytest.mark.parametrize("font", [b"F3", b"F4", b"F5"])
@pytest.mark.parametrize("label", [b"Ta\\340ng 2", b"Ca\\340u thang", b"T\\300NG"])
def test_pdf_page_texts_legacy_font_with_accents_is_none(font: bytes, label: bytes) -> None:
    """NO-686: VNI ghi dấu bằng chính chữ Việt Unicode hợp lệ (`Taàng`), nên bảng ký tự không bắt được. Chữ có dấu
    của phông VNI/TCVN3 (kể cả nhúng tập con `ABCDEF+`) bỏ cả trang (OCR đọc lại), dù chỉ một nhãn giữa 480 chữ
    sạch (nhãn không có ký tự rác nào, nên ngưỡng 1 % không cứu được)."""
    assert _texts(_CLEAN_LINES + b"BT /%s 10 Tf 300 50 Td (%s) Tj ET\n" % (font, label)) is None


def test_pdf_page_texts_legacy_font_ascii_is_kept() -> None:
    """Phông VNI chỉ ghi ASCII (số đo, mã trục) thì chữ đúng: trang giữ, dòng đó ra như thường."""
    texts = _texts(_CLEAN_LINES + b"BT /F3 10 Tf 300 50 Td (A-3600) Tj ET\n")
    assert texts is not None
    assert texts[-1].text == "A-3600"


@pytest.mark.parametrize(
    "label",
    [b"Ta\\340ng 2", b"Kha\\371ch", b"Co\\342ng", b"Be\\341p", b"TA\\300NG", b"Hie\\342n", b"Mu\\365i"],
)
def test_pdf_page_texts_vni_pair_under_renamed_font_is_none(label: bytes) -> None:
    """NO-691: phông VNI bị đổi `/BaseFont` (`F1`, `TT0`) thì luật tên phông không bắt được; `/F2` (Helvetica) đứng
    thay cho phông đó. Cặp "nguyên âm + byte dấu VNI" (`aà` = ầ, `aù` = á, `oâ` = ô, `eá` = ế, `eâ` = ê, `uõ` = ũ,
    cả chữ hoa `AÀ`) không có trong tiếng Việt Unicode → bỏ cả trang, dù chỉ một nhãn giữa 480 chữ sạch."""
    assert _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label) is None


@pytest.mark.parametrize(
    "label",
    [
        b"L\\364\\371p",
        b"M\\364\\371i",
        b"Gi\\364\\371i",
        b"Kh\\364\\371p",
        b"C\\364\\365",
        b"G\\364\\365",
        b"L\\324\\331P",
        b"Ky\\371",
        b"Ly\\371",
        b"ky\\365",
        b"KY\\331",
    ],
)
def test_pdf_page_texts_vni_horn_o_and_y_marks_under_renamed_font_is_none(label: bytes) -> None:
    """NO-770: VNI ghi `ơ` bằng `ô` (chữ Việt hợp lệ) nên `ớ ỡ` = `ôù ôõ` (`Lôùp` = Lớp, `Côõ` = Cỡ, cả hoa `LÔÙP`),
    `ý ỹ` = `yù yõ` (`Kyù` = Ký, `kyõ` = kỹ); tiếng Việt Unicode không có hai cặp đó → bỏ trang dưới phông đổi tên."""
    assert _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label) is None


@pytest.mark.parametrize(
    "word",
    [
        "Lớp",
        "Mới",
        "Khớp",
        "Cỡ",
        "Gỡ",
        "Ký",
        "Lý",
        "kỹ",
        "yêu",
        "tôi",
        "cố",
        "ồn",
        "Tôn",
        "Ôm",
        "khuỷu",
        "LỚP",
        "KỸ",
        unicodedata.normalize("NFD", "Lớp Cỡ Ký"),
        "Lơ\N{COMBINING ACUTE ACCENT}p",
        "ô\N{COMBINING ACUTE ACCENT}",
    ],
)
def test_bad_line_keeps_unicode_horn_o_and_y(word: str) -> None:
    """Chữ Việt Unicode có `ô ơ y` (dựng sẵn hay tách dấu NFD — dấu tách là ký tự tổ hợp, không phải `ù õ`) không bị cặp
    `ô`/`y` + `ù õ` của NO-770 bắt. Gọi thẳng `_bad_line` vì `ơ ớ ỡ ỹ` không có trong mã WinAnsi của phông thử."""
    assert not pdf_text._bad_line(list(word))


@pytest.mark.parametrize(
    ("label", "text"),
    [
        (b"H\\362a", "Hòa"),
        (b"Kho\\341", "Khoá"),
        (b"To\\341n", "Toán"),
        (b"Qu\\340", "Quà"),
        (b"Qu\\342n", "Quân"),
        (b"Gi\\371m", "Giùm"),
        (b"Gi\\342y", "Giây"),
        (b"K\\351o", "Kéo"),
        (b"S\\341u", "Sáu"),
        (b"T\\364i", "Tôi"),
        (b"\\324n", "Ôn"),
        (b"Y\\352u", "Yêu"),
        (b"K\\375", "Ký"),
    ],
)
def test_pdf_page_texts_unicode_vowel_pairs_are_kept(label: bytes, text: str) -> None:
    """Cặp nguyên âm có thật trong tiếng Việt Unicode (`òa` kiểu dấu mới — `hoà` kiểu cũ nay theo bảng va chạm —, `oá`
    vần đóng, `uà`/`uâ` sau `q`, `iù`/`iâ` sau `g`, dấu ở nguyên âm đầu của `eo`/`au`; `ôi`, `yê`, `ý` của NO-770) không
    bị luật bigram bắt nhầm: trang giữ, chữ ra đúng."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label)
    assert texts is not None
    assert texts[-1].text == text


@pytest.mark.parametrize("label", [b"PHO\\330NG", b"NGU\\333", b"nh\\265"])
def test_pdf_page_texts_one_legacy_word_among_many_clean_is_none(label: bytes) -> None:
    """NO-641: một nhãn VNI (`PHOØNG`, `NGUÛ`) hay TCVN3 (`nhµ` = nhà, NO-643) giữa 480 chữ sạch chỉ là 0,2 % rác —
    dưới ngưỡng trang — nhưng ký tự rác dính liền chữ cái nên dòng đó sai chữ → bỏ cả trang (OCR đọc lại)."""
    assert _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label) is None


@pytest.mark.parametrize(
    ("label", "text"), [(b"\\33012", "Ø12"), (b"2\\33012a200", "2Ø12a200"), (b"2x\\33012", "2xØ12")]
)
def test_pdf_page_texts_diameter_beside_digits_is_kept(label: bytes, text: str) -> None:
    """Ký hiệu đường kính `Ø` đứng trước chữ số vẫn chỉ tính vào ngưỡng trang, kể cả khi dính chữ cái phía trước
    (`2xØ12`, NO-742): byte dấu VNI/TCVN3 không bao giờ đứng ngay trước chữ số. Thưa thì trang giữ."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label)
    assert texts is not None
    assert texts[-1].text == text


@pytest.mark.parametrize(
    ("label", "text"),
    [
        (b"ENERGY STAR\\256", "ENERGY STAR®"),
        (b"Brand\\256", "Brand®"),
        (b"Ba\\361o", "Baño"),
        (b"ALBA\\321ILERIA", "ALBAÑILERIA"),
        (b"DISE\\321O", "DISEÑO"),
        (b"Fa\\347ade", "Façade"),
    ],
)
def test_pdf_page_texts_western_letters_in_words_are_kept(label: bytes, text: str) -> None:
    """NO-742: chữ Latin thật ngoài tiếng Việt ở vị trí bảng mã cũ không bao giờ đặt byte đó — `®` sau chữ cái
    (`đ` TCVN3 luôn đầu âm tiết), `ñ Ñ` sau nguyên âm (`đ` VNI đầu âm tiết, `ủ ẹ` TCVN3 sau phụ âm), `ç` sau
    `a e i o` (`ỗ ầ` TCVN3 sau phụ âm hay `u`) — không làm bỏ trang; chúng vẫn tính vào ngưỡng 1 % như trước PR 145."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label)
    assert texts is not None
    assert texts[-1].text == text


@pytest.mark.parametrize(
    "label",
    [
        b"\\321a\\341t",
        b"\\256\\336a",
        b"c\\361a",
        b"T\\307ng",
        b"qu\\307n",
        b"h\\344c",
        b"c\\366a",
        b"m\\366a",
        b"ngo\\321o",
        b"qu\\321o",
        b"Ng\\3612",
        b"M\\267",
        b"th\\274ng",
        b"b\\276c",
        b"n\\275ng",
        b"ch\\327m",
        b"t\\350t",
        b"m\\343t",
    ],
)
def test_pdf_page_texts_legacy_words_still_none(label: bytes) -> None:
    """NHA-51: từ đọc thẳng không phải âm tiết Việt mà đọc theo TCVN3/VNI thì phải vẫn bỏ trang, dù chỉ một nhãn giữa
    480 chữ sạch: `Ñaát` = Đất VNI, `®Þa` = địa, `cña` = của, `TÇng`, `quÇn`, `häc` = học, `cöa` = cửa (TCVN3),
    `möa` = mưa (VNI). NO-744: `ngoÑo` = ngoẹo, `quÑo` = quẹo (`Ñ` sau nguyên âm, trước đây lọt), `Ngñ2` = Ngủ dính
    chữ số. NO-740: ký hiệu cho phép dính trong từ (`M·` = Mã, `th¼ng` = thẳng, `b¾c` = bắc, `n½ng` = nẵng, `ch` +
    dấu nhân + `m` = chìm) và `è ã` TCVN3 trước phụ âm tắc (`tèt` = tốt, `mãt` = mót: huyền/ngã không đi với `t`)."""
    assert _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label) is None


@pytest.mark.parametrize(
    ("label", "text"),
    [
        (b"H\\344fele", "Häfele"),
        (b"M\\374ller", "Müller"),
        (b"K\\366nig", "König"),
        (b"\\265F", "µF"),
        (b"\\330BOLT", "ØBOLT"),
        (b"\\251CTY", "©CTY"),
        (b"N\\272", "Nº"),
        (b"na\\357ve", "naïve"),
        (b"No\\353l", "Noël"),
        (b"kN\\267m", "kN·m"),
        (b"b\\327h", "b\N{MULTIPLICATION SIGN}h"),
    ],
)
def test_pdf_page_texts_foreign_words_are_kept(label: bytes, text: str) -> None:
    """NO-744 (NHA-51): chữ nước ngoài không ra âm tiết Việt ở cả ba cách đọc (thẳng, TCVN3, VNI) thì giữ trang, chữ
    ra đúng: umlaut sau phụ âm (`Häfele` → `họfele`, `fele` không phải vần Việt), rác đầu từ (`µF`, `ØBOLT`, `©CTY`),
    `º ï ë`. Ký hiệu bản vẽ dính chữ không thành âm tiết (`kN·m` → `knãm`, `b` + dấu nhân + `h` → `bìh`) cũng giữ
    (NO-740)."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label)
    assert texts is not None
    assert texts[-1].text == text


@pytest.mark.parametrize("label", [b"C\\343", b"S\\350", b"So\\341", b"S\\324N", b"l\\355p", b"Ho\\340"])
def test_pdf_page_texts_collision_words_are_none(label: bytes) -> None:
    """NO-855: đọc thẳng và đọc TCVN3/VNI đều là âm tiết hợp lệ (`Cã`/Có, `Sè`/Số, `líp`/lớp TCVN3; `Soá`/Số,
    `SÔN`/SƠN, `Hoà`/Hồ VNI) — luật chính tả không quyết được, bảng tần suất trên chữ CAD thật (`LEGACY_PREFERRED`)
    quyết: một nhãn giữa 480 chữ sạch vẫn bỏ trang. `Hoà` dấu kiểu cũ đứng riêng là giới hạn đã nhận: chữ CAD thật
    có 126 lần `hoà` cần giải mã (= hồ), 0 lần `hoà` Unicode; `Hòa` dấu kiểu mới giữ."""
    assert _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label) is None


@pytest.mark.parametrize(("label", "text"), [(b"To\\341i", "Toái"), (b"Mo\\343i", "Moãi"), (b"M\\343", "Mã")])
def test_pdf_page_texts_collision_words_outside_the_table_are_kept(label: bytes, text: str) -> None:
    """Va chạm ngoài bảng giữ trang (giới hạn đã nhận, NO-855): `toái` là từ thật ("phiền toái"), `Mã` gặp ở chữ
    Unicode nhiều hơn chữ mã cũ, `moãi` chưa gặp trong chữ CAD đo được."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td (%s) Tj ET\n" % label)
    assert texts is not None
    assert texts[-1].text == text


def test_bad_line_collision_words_trust_unicode_only_letters() -> None:
    """Dòng có chữ chỉ Unicode viết được (`ư`, `đ`, `ộ`) là chữ Unicode thật: bảng va chạm không xét (`Dùng cho
    tường` giữ); cùng từ đứng riêng thì theo bảng (`dùng` = dựng TCVN3 trên chữ CAD thật). Chuỗi NFD cũng nhận ra.
    `DÙNG` đọc TCVN3 vẫn là chính nó nên không va chạm: giữ."""
    assert not pdf_text._bad_line(list("Dùng cho tường"))
    assert not pdf_text._bad_line(list(unicodedata.normalize("NFD", "Dùng cho tường")))
    assert pdf_text._bad_line(list("dùng"))
    assert pdf_text._bad_line(list("Dùng"))
    assert not pdf_text._bad_line(list("DÙNG"))


def test_bad_line_unmapped_glyph_glued_to_letters() -> None:
    """Glyph không ánh xạ (U+FFFD, vùng riêng) dính chữ cái vẫn bỏ dòng dù không đọc được theo bảng mã nào (NO-641);
    đứng riêng thì chỉ tính vào ngưỡng trang."""
    assert pdf_text._bad_line(list("Ph\N{REPLACEMENT CHARACTER}ng"))
    assert pdf_text._bad_line(list("A"))
    assert not pdf_text._bad_line(list("\N{REPLACEMENT CHARACTER} 12"))


def test_pdf_page_texts_kerning_gap_splits_words_for_bigrams() -> None:
    """Finding 2 của review NHA-21: hai từ trong một `TJ` cách bằng kerning (`Cửa âm` → `Ca` … `âm`) không dính
    thành `Caâm` cho luật bigram, vì khoảng trắng PDFium tự chèn trong một đối tượng chữ vẫn mang đối tượng đó."""
    texts = _texts(_CLEAN_LINES + b"BT /F2 10 Tf 300 50 Td [(Ca) -2000 (\\342m)] TJ ET\n")
    assert texts is not None
    assert texts[-1].text == "Ca âm"


@pytest.mark.parametrize(
    ("name", "legacy"),
    [
        ("VNI-Times", True),
        ("VNI Times", True),
        ("VNI_Times", True),
        ("VNITimes", True),
        ("ABCDEF+VNI-Helve", True),
        (".VnTime", True),
        ("VnArial", True),
        ("ABCDEF+.VnTimeH", True),
        ("VNF-Futura", False),
        ("VNM-Sans", False),
        ("Vnpro", False),
        ("ABCDEF+Arial", False),
        ("Helvetica", False),
    ],
)
def test_legacy_font_name_pattern(name: str, legacy: bool) -> None:
    """VNI (`VNI-`, `VNI `, `VNI_`, `VNI` liền tên) và TCVN3 khớp, cả sau tiền tố tập con; phông Unicode tên bắt đầu
    bằng `VN`/`Vn` (`VNF-*`, `VNM-*`, `Vnpro`) thì không."""
    assert (pdf_text._LEGACY_FONT.match(name) is not None) is legacy


@pytest.mark.parametrize(("clean", "expected"), [(99, None), (199, "\N{COPYRIGHT SIGN}")])
def test_pdf_page_texts_junk_threshold_boundary(clean: int, expected: str | None) -> None:
    """Đúng 1 % rác (99 ký tự sạch + 1) → `None`; dưới 1 % (199 + 1) → giữ trang, kể cả dòng có ký tự lạ."""
    lines = [b"A" * 50] * (clean // 50) + [b"A" * (clean % 50)]
    ops = b"".join(b"BT /F2 4 Tf 50 %d Td (%s) Tj ET\n" % (100 + 10 * i, line) for i, line in enumerate(lines))
    texts = _texts(ops + b"BT /F2 10 Tf 300 50 Td (\\251) Tj ET\n")
    assert (texts if texts is None else texts[-1].text) == expected


def test_is_junk_marks_lone_surrogates() -> None:
    """Nửa cặp thay thế UTF-16 (U+D800…U+DFFF, phông có bảng `ToUnicode` hỏng) là rác; chữ Việt, số thì không."""
    assert pdf_text._is_junk("\ud800")
    assert pdf_text._is_junk("\udfff")
    assert not any(map(pdf_text._is_junk, "Ặ3ư°"))
    # NO-643: `µ` là chữ `à` của TCVN3, không còn trong danh sách ký hiệu cho phép.
    assert pdf_text._is_junk("\N{MICRO SIGN}")


def test_pdf_page_texts_skip_invisible_text() -> None:
    """Chữ ẩn (`3 Tr`, lớp OCR của PDF quét) không có trên PNG nên bị bỏ; trang chỉ có chữ ẩn → `None` (OCR)."""
    hidden = b"BT 3 Tr /F2 10 Tf 100 700 Td (AN) Tj ET\n"
    assert _texts(hidden) is None
    # `Tr` thuộc trạng thái đồ hoạ, không tự trở lại sau `ET`: chữ hiện phải đặt lại `0 Tr`.
    texts = _texts(hidden + b"BT 0 Tr /F2 10 Tf 100 600 Td (HIEN) Tj ET\n")
    assert texts is not None
    assert [t.text for t in texts] == ["HIEN"]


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
    # Mọi dòng đều bị bỏ → `None`, không phải `()`: lớp chữ rỗng không được thay chỗ OCR.
    assert _texts(b"BT /F2 4 Tf 50 700 Td (" + b"A" * 65 + b") Tj ET\n") is None


def test_pdf_page_texts_caps_runs_and_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tệp ác ý nhiều chữ: vượt trần số dòng (`MAX_TEXTS`) hay số ký tự (`_MAX_CHARS`, tính cả `\\r\\n` PDFium chèn
    giữa hai đối tượng — 5 dòng `Ln` là ≥ 18 ký tự) → `None` (OCR cả trang), không cắt cụt; đúng trần thì giữ."""
    ops = b"".join(b"BT /F2 10 Tf 100 %d Td (L%d) Tj ET\n" % (100 + 12 * i, i) for i in range(5))
    monkeypatch.setattr(pdf_text, "MAX_TEXTS", 5)
    texts = _texts(ops)
    assert texts is not None
    assert len(texts) == 5
    monkeypatch.setattr(pdf_text, "MAX_TEXTS", 4)
    assert _texts(ops) is None
    monkeypatch.setattr(pdf_text, "MAX_TEXTS", 5)
    monkeypatch.setattr(pdf_text, "_MAX_CHARS", 17)
    assert _texts(ops) is None


_GLYPH_EM = 0.667
"""Bề rộng chung của A B E K P S V X Y trong Helvetica (phần cỡ chữ): xếp được từng glyph mà không cần bảng phông."""


def _glyph_ops(line: str, *, x: float = 50, y: float = 700, size: float = 10, up: bool = False) -> bytes:
    """`line` viết mỗi glyph một đối tượng chữ như PDF in từ trình duyệt; dấu cách là khe; `up` = xoay 90° đọc lên."""
    ops, along = [], 0.0
    for char in line:
        if char != " ":
            at = (f"0 1 -1 0 {x} {y + along}" if up else f"1 0 0 1 {x + along} {y}") + " Tm"
            ops.append(f"BT /F2 {size} Tf {at} ({char}) Tj ET\n")
        along += size * (_GLYPH_EM if char != " " else 0.278)
    return "".join(ops).encode()


@pytest.mark.parametrize("up", [False, True])
def test_pdf_page_texts_joins_one_glyph_objects_into_lines(up: bool) -> None:
    """Mỗi glyph một đối tượng: cùng dòng thì ghép lại, khe thành dấu cách; dòng khác (hay cột khác) không dính vào."""
    texts = _texts(_glyph_ops("BEP VA", up=up) + _glyph_ops("KE", x=250, y=500, up=up))
    assert texts is not None
    assert [item.text for item in texts] == ["BEP VA", "KE"]
    wide, high = (texts[0].box.x_max - texts[0].box.x_min, texts[0].box.y_max - texts[0].box.y_min)
    assert (high > 2 * wide) if up else (wide > 2 * high)


def test_pdf_page_texts_keeps_objects_apart_when_the_page_is_not_fragmented() -> None:
    """Trang CAD ghi mỗi nhãn một đối tượng: hai nhãn sát nhau vẫn là hai chuỗi, kể cả khi có vài nhãn một ký tự."""
    labels = b"BT /F2 10 Tf 50 700 Td (BEP) Tj ET\nBT /F2 10 Tf 71 700 Td (KE) Tj ET\n"
    texts = _texts(labels + b"BT /F2 10 Tf 300 300 Td (A) Tj ET\n")
    assert texts is not None
    assert [item.text for item in texts] == ["BEP", "KE", "A"]


def test_pdf_page_texts_splits_an_overlong_joined_line_between_words() -> None:
    """Dòng ghép quá 64 ký tự được cắt ở dấu cách thay vì bị bỏ; một từ quá dài thì cắt ở glyph, không mất chữ."""
    line = " ".join(["BEPKE"] * 14)
    texts = _texts(_glyph_ops(line, size=4))
    assert texts is not None
    assert len(texts) == 2
    assert all(len(item.text) <= 64 for item in texts)
    assert " ".join(item.text for item in texts) == line
    word = _texts(_glyph_ops("A" * 70, size=4))
    assert word is not None
    assert "".join(item.text for item in word) == "A" * 70


def test_pdf_page_texts_does_not_join_stacked_horizontal_lines() -> None:
    """Hai dòng chữ ngang sát nhau và cột số một chữ số (mỗi số một đối tượng) không dính nhau theo chiều dọc."""
    column = b"".join(_glyph_ops(digit, x=300, y=700 - 11 * i) for i, digit in enumerate("AKEP"))
    texts = _texts(_glyph_ops("BEP") + _glyph_ops("KEP", y=689) + column)
    assert texts is not None
    assert [item.text for item in texts] == ["BEP", "KEP", "A", "K", "E", "P"]


def test_lines_read_a_space_only_object_as_a_word_gap() -> None:
    """Đối tượng chỉ có khoảng trắng (không hộp) không thành dòng riêng, mà là dấu cách trước glyph kế dù khe ~0."""
    glyphs: list[pdf_text.Run] = [
        (1, ["A"], (0.0, 0.0, 6.0, 10.0)),
        (2, [" "], None),
        (3, ["B"], (6.5, 0.0, 12.5, 10.0)),
    ]
    assert pdf_text._lines(glyphs, frozenset()) == [(1, list("A B"), (0.0, 0.0, 12.5, 10.0))]


def test_pdf_page_texts_errors_follow_render_path() -> None:
    """Không phải PDF → `FILE_TYPE_MISMATCH`; trang ngoài khoảng → `VALIDATION` (cùng mã với `render_pdf_page`)."""
    with pytest.raises(VisionError, match="FILE_TYPE_MISMATCH"):
        pdf_page_texts(b"not a pdf", 0, 10, 10)
    with pytest.raises(VisionError, match="VALIDATION"):
        pdf_page_texts(synthetic.make_pdf(1), 3, 10, 10)
