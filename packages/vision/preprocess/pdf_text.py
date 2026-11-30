"""Đọc **lớp chữ** của một trang PDF vector bằng PDFium, thay OCR cho trang có chữ thật (NHA-14).

PDF xuất từ CAD giữ chữ dưới dạng ký tự: đọc thẳng thì đúng dấu tiếng Việt, đúng `'` `"` của feet-inch, đúng
`i=2%` / `+3.600` — thứ OCR hay đọc sai. Mỗi đối tượng chữ của PDF (một lệnh `Tj`/`TJ`, thường là một chữ của CAD)
thành một `TextPx` theo **khung điểm ảnh của PNG `render_pdf_page` dựng cho cùng trang**: người gọi đưa khổ ảnh
thật, nên tỉ lệ và `/Rotate` khớp kể cả khi ảnh bị hạ dpi hay `cap_pixels` cắt vài điểm.

Trang không dùng được → `None` (người gọi giữ OCR): không có ký tự nhìn thấy nào (chữ ẩn `3 Tr` — lớp OCR của PDF
quét — bị bỏ), ≥ `_JUNK_RATIO` ký tự là glyph không ánh xạ hay mã 8-bit cũ (VNI/TCVN3 dựng bằng phông Latin ra
"Maët baèng"), một dòng có ký tự rác dính liền chữ cái (`PHOØNG`, NO-641) hay cặp "nguyên âm + byte dấu VNI" mà
tiếng Việt Unicode không có (`Taàng`, NO-691), có chữ ngoài ASCII của phông VNI/TCVN3 (nhận theo tên phông: `Taàng`
toàn ký tự Việt hợp lệ nhưng sai dấu), không còn dòng nào dùng được, hoặc chạm trần ký tự/dòng (không cắt cụt im
lặng: OCR đọc cả trang).
Mọi lời gọi PDFium nằm trong `PDF_LOCK`, dùng chung `_open_document`/`_open_page` nên tệp hỏng cho đúng mã lỗi của
đường dựng ảnh (kể cả lỗi pdfium khi mở trang chữ: `_open_page` đổi thành `FILE_CORRUPT`).
"""

import ctypes
import logging
import re
import string
import unicodedata
from collections.abc import Iterator
from typing import Final

import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]  # ctypes sinh tự động, không stub

from packages.ml_contracts.artifacts import MAX_TEXTS, BoxPx, TextPx
from packages.vision.preprocess.pdf import PDF_LOCK, _open_document, _open_page, _page_size_pt
from packages.vision.preprocess.pdf_vector import Affine, _display_transform

__all__ = ["pdf_page_texts"]

_log: Final = logging.getLogger(__name__)

type Box = tuple[float, float, float, float]
"""Hộp `(trái, dưới, phải, trên)` theo toạ độ trang PDF."""
type Run = tuple[int, list[str], Box | None]
"""Một đối tượng chữ đang gom: `(địa chỉ đối tượng, ký tự, hộp của ký tự không trắng)`."""

_MAX_CHARS: Final = 200_000
"""Trần số ký tự một trang (K13, tính cả ký tự PDFium tự chèn): bản vẽ thật cỡ 10³-10⁴, tệp ác ý có thể khai hàng
triệu. Vượt → `None` (OCR), không đọc nửa trang."""
_JUNK_RATIO: Final = 0.01
"""Từ 1 % ký tự không trắng là rác thì bỏ cả trang: OCR đọc lại an toàn hơn để vài nhãn rác lẫn vào chữ đúng.
Một `©` ở khung tên giữa vài trăm ký tự sạch vẫn qua; trang ghi `Ø` đường kính dày đặc sẽ quay về OCR như cũ."""
_VIETNAMESE: Final = frozenset("ÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝàáâãèéêìíòóôõùúýĂăĐđĨĩŨũƠơƯư")
"""Chữ tiếng Việt Unicode nằm trong khoảng Latin-1 Supplement … Latin Extended-B (phần còn lại ở U+1EA0+)."""
_SYMBOLS: Final = frozenset("°±²³·¼½¾\N{MULTIPLICATION SIGN}")
"""Ký hiệu bản vẽ hợp lệ trong cùng khoảng (độ, cộng trừ, mũ, chấm nhân `kN·m`, nhân, phân số feet-inch).

Đã đối chiếu bảng TCVN3 (NO-643): `µ` (= `à`) bị bỏ vì bản vẽ xây dựng đo mm/m, không dùng µm. `·` (= `ã`), dấu
nhân (= `ì`), `¼ ½ ¾` (= `ẳ ẵ ắ`) cũng là chữ TCVN3 nhưng dùng thật trên bản vẽ nên giữ — chữ TCVN3 chỉ gồm chúng còn
lọt (NO-740)."""
_PUA: Final = range(0xE000, 0xF900)
"""Vùng dùng riêng: phông nhúng không có bảng `ToUnicode` hay trả mã glyph ở đây."""
_LEGACY_FONT: Final = re.compile(r"(?:[A-Z]{6}\+)?(?:VNI[-_ ]?[A-Za-z]|\.?Vn[A-Z])")
"""Tên phông tiếng Việt 8-bit cũ: VNI (`VNI-Times`, `VNI Times`, `VNI_Times`, `VNITimes`), TCVN3/ABC (`.VnTime`,
`VnArial`), có thể sau tiền tố tập con
`ABCDEF+`. VNI vẽ dấu bằng mã Latin-1 trùng chữ Việt Unicode (`Taàng`), nên chỉ tên phông mới bắt được (NO-686).
Phân biệt hoa thường: phông Unicode `VNF-*`, `VNM-*`, `Vnpro` không khớp (chúng có lớp chữ đúng)."""
_VNI_MARKS: Final = {"a": "àáâãèéêùúõ", "e": "àáâãèéêùúõ", "o": "âùõ", "u": "ùõ", "ô": "ùõ", "y": "ùõ"}
"""Byte dấu VNI (chữ thường) trùng chữ Việt Unicode mà không bao giờ đứng sau nguyên âm đó trong tiếng Việt
Unicode (NO-691): không có vần `aa ae ea ee`, dấu của `ao au eo` luôn ở nguyên âm đầu, không có `oâ uù uõ`. VNI ghi
`ơ` bằng `ô` nên `ớ ỡ` = `ôù ôõ` (`Lôùp` = Lớp), `ý ỹ` = `yù yõ` (`Kyù` = Ký); tiếng Việt Unicode không có vần
`ôu ôo yu yo` (vần `uyu` đặt dấu ở `y`: `khuỷu`) nên hai cặp này không va chữ thật (NO-770). Bỏ có chủ ý `o` + `à á ã`
(`hoà`, `toán`), `u` + `à á â` (`quà`, `quân`), `i` (`giùm`, `già`, `giây`): VNI ghi `ồ ố ỗ` bằng đúng các cặp đó nên
chữ VNI chỉ gồm chúng còn lọt (NO-741)."""
_LEGIT_AFTER: Final = {
    "®": string.ascii_letters,
    "§": string.ascii_letters,
    "ñ": "aeiouAEIOU",
    "Ñ": "aeiouAEIOU",
    "ç": "aeioAEIO",
    "Ç": "aeioAEIO",
}
"""Chữ đứng trước mà sau nó byte rác này **không thể** là chữ mã cũ (NO-742), nên dính chữ cái cũng không bỏ trang.

`® §` = `đ Đ` TCVN3, luôn đầu âm tiết (`STAR®`). `ñ Ñ` = `đ Đ` VNI (đầu âm tiết) và `ủ ẹ` TCVN3 (sau phụ âm: `cña`)
→ chỉ hợp lệ sau nguyên âm (`Baño`, `DISEÑO`). `ç Ç` không có trong VNI, là `ỗ ầ` TCVN3 sau phụ âm hay `u` (`TÇng`,
`quÇn`, `chuçi`) → hợp lệ sau `a e i o` (`Façade`). `ä ö ü` không có mặt: sau phụ âm chúng là `ọ ử ỹ` TCVN3, `ư` VNI
(`häc`, `cöa`, `möa`), trùng đúng chỗ của tiếng Đức (`Häfele` về OCR, NO-744)."""


def _is_junk(char: str) -> bool:
    """Ký tự không ánh xạ (U+FFFD, vùng riêng, nửa cặp thay thế, mã điều khiển) hay chữ Latin mở rộng không có
    trong tiếng Việt.

    VNI/TCVN3 là phông 8-bit vẽ dấu tiếng Việt lên mã Latin-1: qua PDFium chúng ra `ë ñ ö ø û ©`… — những chữ
    tiếng Việt Unicode không bao giờ dùng.
    """
    code = ord(char)
    if char == "\N{REPLACEMENT CHARACTER}" or code in _PUA or 0xD800 <= code <= 0xDFFF:
        return True
    if unicodedata.category(char) == "Cc" and not char.isspace():
        return True
    return 0xA1 <= code <= 0x24F and char not in _VIETNAMESE and char not in _SYMBOLS


def _chars(textpage: ctypes.c_void_p, count: int) -> Iterator[tuple[int, str, Box]]:
    """`(đối tượng chữ, ký tự, hộp lỏng)` của từng ký tự thật nhìn thấy trong `count` ký tự đầu; giữ `PDF_LOCK`.

    Ký tự PDFium tự chèn giữa hai đối tượng (khoảng trắng, xuống dòng) không có đối tượng chữ nên bị bỏ — hai đối
    tượng đã là hai dòng; khoảng trắng tự chèn ở khoảng kerning **trong** một `TJ` mang đối tượng đó nên được giữ, từ
    không dính nhau (`Ca âm`, finding 2 review NHA-21). Chữ chế độ
    vẽ `3 Tr` (ẩn — lớp OCR mà máy quét đặt dưới ảnh) cũng bỏ: nó không có trên PNG. Hộp lỏng lấy theo cao phông,
    gần hộp dòng của OCR hơn hộp nét chữ. Lỗi ánh xạ Unicode → U+FFFD (tính là rác).
    """
    rect = pdfium_c.FS_RECTF()
    for index in range(count):
        handle = pdfium_c.FPDFText_GetTextObject(textpage, index)
        obj = ctypes.cast(handle, ctypes.c_void_p).value
        if not obj or pdfium_c.FPDFTextObj_GetTextRenderMode(handle) == pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE:
            continue
        code = pdfium_c.FPDFText_GetUnicode(textpage, index)
        mapped = code < 0x110000 and not pdfium_c.FPDFText_HasUnicodeMapError(textpage, index)
        pdfium_c.FPDFText_GetLooseCharBox(textpage, index, ctypes.byref(rect))
        yield obj, chr(code) if mapped else "\N{REPLACEMENT CHARACTER}", (rect.left, rect.bottom, rect.right, rect.top)


def _union(box: Box | None, other: Box) -> Box:
    """Hộp bao của hai hộp (`None` là hộp rỗng)."""
    if box is None:
        return other
    return (min(box[0], other[0]), min(box[1], other[1]), max(box[2], other[2]), max(box[3], other[3]))


def _runs(chars: Iterator[tuple[int, str, Box]]) -> list[Run]:
    """Gom ký tự liền nhau của cùng đối tượng chữ thành một dòng; hộp chỉ tính ký tự không trắng."""
    runs: list[Run] = []
    for obj, char, box in chars:
        if not runs or runs[-1][0] != obj:
            runs.append((obj, [], None))
        _, text, run_box = runs[-1]
        text.append(char)
        if not char.isspace():
            runs[-1] = (obj, text, _union(run_box, box))
    return runs


def _legacy_font(obj: int) -> bool:
    """Đối tượng chữ `obj` dùng phông tiếng Việt 8-bit cũ (`_LEGACY_FONT`, theo `/BaseFont`); giữ `PDF_LOCK`."""
    font = pdfium_c.FPDFTextObj_GetFont(ctypes.cast(obj, pdfium_c.FPDF_PAGEOBJECT))
    if not font:
        return False
    size = pdfium_c.FPDFFont_GetBaseFontName(font, None, 0)
    name = ctypes.create_string_buffer(size)
    pdfium_c.FPDFFont_GetBaseFontName(font, name, size)
    return _LEGACY_FONT.match(name.value.decode("latin-1")) is not None


def _has_legacy_text(runs: list[Run]) -> bool:
    """Có dòng chứa ký tự ngoài ASCII của phông 8-bit cũ: chữ đó sai dấu, dù từng ký tự đều là chữ Việt hợp lệ.

    Dòng chỉ ASCII (số đo, mã trục) của cùng phông vẫn đúng nên không tính. Giữ `PDF_LOCK`.
    """
    return any(not "".join(text).isascii() and _legacy_font(obj) for obj, text, _ in runs)


def _glued_junk(prev: str, char: str, nxt: str) -> bool:
    """`char` là byte rác dính liền chữ cái ở vị trí mà chữ mã 8-bit cũ có thể đặt nó (NO-641, NO-742).

    Byte dấu VNI/TCVN3 nằm trong từ, theo sau là phụ âm cuối hay hết từ, không bao giờ ngay trước chữ số: rác trước
    chữ số là ký hiệu (`2xØ12`). Byte trong `_LEGIT_AFTER` đứng sau chữ bảng mã cũ không cho phép là chữ thật.
    """
    if not _is_junk(char) or nxt.isdigit() or prev in _LEGIT_AFTER.get(char, ""):
        return False
    return prev.isalpha() or nxt.isalpha()


def _bad_line(text: list[str]) -> bool:
    """Dòng có dấu hiệu chữ mã 8-bit cũ, dù cả trang dưới `_JUNK_RATIO`: một nhãn sai đủ làm sai chuỗi đề xuất.

    Hai luật, không ngưỡng số: `_glued_junk` (`PHOØNG`, `nhµ`, `Ñaát`; ký hiệu đứng riêng `© CTY` không tính) và cặp
    `_VNI_MARKS` (`Taàng`; NO-691). Hai đầu dòng đệm khoảng trắng để ký tự đầu/cuối có láng giềng.
    """
    padded = [" ", *text, " "]
    return any(
        char.lower() in _VNI_MARKS.get(prev.lower(), "") or _glued_junk(prev, char, nxt)
        for prev, char, nxt in zip(padded, padded[1:], padded[2:], strict=False)
    )


def _usable(runs: list[Run]) -> bool:
    """Có ký tự không trắng, rác dưới `_JUNK_RATIO` của chúng và không dòng nào `_bad_line`."""
    visible = [char for _, text, _ in runs for char in text if not char.isspace()]
    if not visible or sum(map(_is_junk, visible)) >= _JUNK_RATIO * len(visible):
        return False
    return not any(_bad_line(text) for _, text, _ in runs)


def _to_px(box: Box, display: Affine, scale: tuple[float, float], size: tuple[int, int]) -> BoxPx | None:
    """Hộp trang PDF → hộp điểm ảnh, kẹp trong ảnh, làm tròn 2 chữ số; nằm trọn ngoài ảnh → `None`.

    `/Rotate` chỉ là bội 90° nên hai góc đối của hộp vẫn là hai góc đối sau phép biến đổi.
    """
    a, b, c, d, e, f = display
    corners = [(a * x + c * y + e, b * x + d * y + f) for x, y in ((box[0], box[1]), (box[2], box[3]))]
    xs = sorted(round(min(max(x * scale[0], 0.0), size[0]), 2) for x, _ in corners)
    ys = sorted(round(min(max(y * scale[1], 0.0), size[1]), 2) for _, y in corners)
    if xs[0] >= xs[1] or ys[0] >= ys[1]:
        return None
    return BoxPx(x_min=xs[0], y_min=ys[0], x_max=xs[1], y_max=ys[1])


def _item(run: Run, display: Affine, scale: tuple[float, float], size: tuple[int, int]) -> TextPx | None:
    """Một `TextPx` (độ chắc 1,0: chữ đọc thẳng, không đoán); chuỗi NFC rồi `strip` như bộ OCR.

    Chuỗi rỗng, dài quá 64 ký tự (trần `TextPx`, bộ OCR cũng bỏ) hay hộp ngoài ảnh → `None`.
    """
    _, chars, box = run
    text = unicodedata.normalize("NFC", "".join(chars)).strip()
    if not text or box is None or len(text) > 64:
        return None
    pixels = _to_px(box, display, scale, size)
    return None if pixels is None else TextPx(text=text, box=pixels, confidence=1.0)


def pdf_page_texts(data: bytes, page_index: int, width_px: int, height_px: int) -> tuple[TextPx, ...] | None:
    """Chữ của trang `page_index` theo khung ảnh `width_px x height_px` của `render_pdf_page` cùng trang.

    `None` khi trang không có lớp chữ dùng được (xem docstring module), không bao giờ là tuple rỗng. Đồng bộ, giữ
    `PDF_LOCK` — người gọi async đưa ra `asyncio.to_thread`. Lỗi như `render_pdf_page`.
    """
    with PDF_LOCK:
        pdf = _open_document(data)
        try:
            _page_size_pt(pdf, page_index)  # `page_index` ngoài khoảng → VALIDATION
            with _open_page(pdf, page_index) as page:
                display, width_pt, height_pt = _display_transform(page)
                textpage = page.get_textpage()
                try:
                    count = pdfium_c.FPDFText_CountChars(textpage.raw)
                    runs = None if count > _MAX_CHARS else _runs(_chars(textpage.raw, count))
                    legacy = runs is not None and _has_legacy_text(runs)
                finally:
                    textpage.close()
        finally:
            pdf.close()
    if runs is None:
        _log.warning("pdf_text_too_many_chars", extra={"page": page_index, "count": count})
        return None
    if legacy or not _usable(runs):
        return None
    scale, size = (width_px / width_pt, height_px / height_pt), (width_px, height_px)
    items = tuple(item for item in (_item(run, display, scale, size) for run in runs) if item is not None)
    if len(items) > MAX_TEXTS:
        _log.warning("pdf_text_too_many_runs", extra={"page": page_index, "count": len(items)})
        return None
    return items or None
