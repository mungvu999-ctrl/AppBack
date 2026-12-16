"""Đọc **lớp chữ** của một trang PDF vector bằng PDFium, thay OCR cho trang có chữ thật (NHA-14).

PDF xuất từ CAD giữ chữ dưới dạng ký tự: đọc thẳng thì đúng dấu tiếng Việt, đúng `'` `"` của feet-inch, đúng
`i=2%` / `+3.600` — thứ OCR hay đọc sai. Mỗi đối tượng chữ của PDF (một lệnh `Tj`/`TJ`, thường là một chữ của CAD)
thành một `TextPx` theo **khung điểm ảnh của PNG `render_pdf_page` dựng cho cùng trang**: người gọi đưa khổ ảnh
thật, nên tỉ lệ và `/Rotate` khớp kể cả khi ảnh bị hạ dpi hay `cap_pixels` cắt vài điểm.

Trang không dùng được → `None` (người gọi giữ OCR): không có ký tự nhìn thấy nào (chữ ẩn `3 Tr` — lớp OCR của PDF
quét — bị bỏ), ≥ `_JUNK_RATIO` ký tự là glyph không ánh xạ hay mã 8-bit cũ (VNI/TCVN3 dựng bằng phông Latin ra
"Maët baèng"), một dòng có từ đọc thẳng không phải âm tiết Việt mà đọc theo TCVN3/VNI thì phải (`PHOØNG`, `cña`,
`M·`; NHA-51), glyph không ánh xạ dính chữ cái hay cặp "nguyên âm + byte dấu VNI" mà tiếng Việt Unicode không có
(`Taàng`, NO-691), có chữ ngoài ASCII của phông VNI/TCVN3 (nhận theo tên phông: `Taàng` toàn ký tự Việt hợp lệ nhưng
sai dấu), không còn dòng nào dùng được, hoặc chạm trần ký tự/dòng (không cắt cụt im lặng: OCR đọc cả trang).
Mọi lời gọi PDFium nằm trong `PDF_LOCK`, dùng chung `_open_document`/`_open_page` nên tệp hỏng cho đúng mã lỗi của
đường dựng ảnh (kể cả lỗi pdfium khi mở trang chữ: `_open_page` đổi thành `FILE_CORRUPT`).
"""

import ctypes
import logging
import math
import re
import unicodedata
from collections.abc import Iterator
from typing import Final

import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]  # ctypes sinh tự động, không stub

from packages.domain.drawing_set.legacy_collisions import LEGACY_PREFERRED
from packages.domain.drawing_set.legacy_text import (
    TCVN3,
    TCVN3_UPPER_ONLY,
    collides,
    decode_as,
    has_unicode_vietnamese,
    is_syllable,
)
from packages.ml_contracts.artifacts import MAX_TEXTS, BoxPx, TextPx
from packages.vision.preprocess.pdf import PDF_LOCK, _open_document, _open_page, _page_size_pt
from packages.vision.preprocess.pdf_vector import Affine, _display_transform

__all__ = ["pdf_page_texts"]

_log: Final = logging.getLogger(__name__)

type Box = tuple[float, float, float, float]
"""Hộp `(trái, dưới, phải, trên)` theo toạ độ trang PDF."""
type Run = tuple[int, list[str], Box | None]
"""Một đối tượng chữ đang gom: `(địa chỉ đối tượng, ký tự, hộp của ký tự không trắng)`."""
type Piece = tuple[int, list[str], Box, bool]
"""Một mảnh của dòng `_lines` đang gom: `(đối tượng, ký tự, hộp, có dấu cách trước)`."""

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
nhân (= `ì`), `¼ ½ ¾` (= `ẳ ẵ ắ`) cũng là chữ TCVN3 nhưng dùng thật trên bản vẽ nên giữ; dính trong từ thì luật âm
tiết quyết (`kN·m` giữ, `M·` = Mã bỏ trang; NO-740, NHA-51)."""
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
chữ VNI chỉ gồm chúng lọt luật này khi cách đọc Unicode cũng là âm tiết hợp lệ (`Soá`, `Toái`; NO-741) — bảng
`LEGACY_PREFERRED` của `_legacy_word` bắt lại phần có tần suất (`Soá`), còn `Toái` giữ (NO-855)."""
_WORD: Final = re.compile(rf"(?:[^\W\d_]|[{re.escape(''.join(TCVN3) + ''.join(TCVN3_UPPER_ONLY))}])+")
"""Một từ để xét âm tiết: chữ cái hay mã bảng TCVN3 liền nhau (`· ¼ ½ ¾ µ ®`, dấu nhân cũng là chữ TCVN3)."""
_PDFIUM_HYPHEN: Final = 0x02
"""PDFium trả mã 2 cho dấu `-` mà nó đoán là gạch nối cuối dòng (`KT-` rồi `02` ở đối tượng sau): vẫn là `-` thật
trên trang, không phải glyph không ánh xạ."""
_LINE_ALIGN: Final = 0.2
"""Hai mảnh chữ cùng dòng khi đỉnh và đáy (cạnh trái/phải của chữ dọc) lệch nhau không quá 0,2 cỡ chữ."""
_LINE_OVERLAP: Final = 0.25
"""Mảnh sau được chờm lên mảnh trước tới 0,25 cỡ chữ: kerning của cặp glyph (`P.`, `TY`, `ưở`) kéo hộp lỏng chờm
nhau ~0,05-0,2 cỡ chữ."""
_LINE_GAP: Final = 0.6
"""Khe tối đa giữa hai mảnh của một dòng: hơn một dấu cách (~0,25-0,3 cỡ chữ), kém hai ký tự."""
_WORD_GAP: Final = 0.1
"""Khe hơn 0,1 cỡ chữ là dấu cách giữa hai từ; glyph trong một từ có hộp lỏng chạm nhau (khe ~0)."""
_LINE_MAX_CHARS: Final = 64
"""Trần độ dài một chuỗi `TextPx` (bộ OCR cũng bỏ chuỗi dài hơn)."""
_DIAMETER: Final = re.compile(r"[Øø](?=\d)")
"""Ký hiệu đường kính trước chữ số (`2xØ12`, `%%c` của CAD) là chỗ cắt từ, không phải `ỉ` TCVN3 (NO-742)."""


def _unmapped(char: str) -> bool:
    """Glyph không ánh xạ được: U+FFFD, vùng riêng, nửa cặp thay thế, mã điều khiển (không phải khoảng trắng)."""
    code = ord(char)
    if char == "\N{REPLACEMENT CHARACTER}" or code in _PUA or 0xD800 <= code <= 0xDFFF:
        return True
    return unicodedata.category(char) == "Cc" and not char.isspace()


def _is_junk(char: str) -> bool:
    """Ký tự không ánh xạ hay chữ Latin mở rộng không có trong tiếng Việt.

    VNI/TCVN3 là phông 8-bit vẽ dấu tiếng Việt lên mã Latin-1: qua PDFium chúng ra `ë ñ ö ø û ©`… — những chữ
    tiếng Việt Unicode không bao giờ dùng.
    """
    return _unmapped(char) or (0xA1 <= ord(char) <= 0x24F and char not in _VIETNAMESE and char not in _SYMBOLS)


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
        code = ord("-") if code == _PDFIUM_HYPHEN else code
        mapped = code < 0x110000 and not pdfium_c.FPDFText_HasUnicodeMapError(textpage, index)
        pdfium_c.FPDFText_GetLooseCharBox(textpage, index, ctypes.byref(rect))
        yield obj, chr(code) if mapped else "\N{REPLACEMENT CHARACTER}", (rect.left, rect.bottom, rect.right, rect.top)


def _upright(textpage: ctypes.c_void_p, count: int) -> frozenset[int]:
    """Các đối tượng chữ viết dọc (góc ký tự gần 90° hay 270° hơn 0° và 180°); giữ `PDF_LOCK`."""
    angles: dict[int, float] = {}
    for index in range(count):
        obj = ctypes.cast(pdfium_c.FPDFText_GetTextObject(textpage, index), ctypes.c_void_p).value
        if obj and obj not in angles:
            angles[obj] = pdfium_c.FPDFText_GetCharAngle(textpage, index)
    return frozenset(obj for obj, angle in angles.items() if abs(math.sin(angle)) > abs(math.cos(angle)))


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


def _next_on_line(box: Box, other: Box, *, upright: bool) -> float | None:
    """Khe từ `box` tới `other` theo chiều đọc, tính bằng phần cỡ chữ, khi `other` đi tiếp ngay sau `box` trên cùng
    dòng (ngang, hay dọc khi `upright`: chữ xoay 90°); không phải → `None`. Chữ ngang không bao giờ ghép theo chiều
    dọc: hai dòng xếp chồng, hay cột số một chữ số, cũng có khe nhỏ như hai glyph liền nhau.

    Cùng dòng: hai mép ngang (cột: hai mép dọc) lệch ≤ `_LINE_ALIGN` cỡ chữ; đi tiếp: khe trong
    `[-_LINE_OVERLAP, _LINE_GAP]` cỡ chữ.
    """
    cross = 0 if upright else 1
    size = max(box[cross + 2] - box[cross], other[cross + 2] - other[cross])
    skew = max(abs(box[cross] - other[cross]), abs(box[cross + 2] - other[cross + 2]))
    if size <= 0 or skew > _LINE_ALIGN * size:
        return None
    # Chữ ngang đọc trái → phải; chữ dọc đọc lên (xoay 90°) hay xuống (xoay 270°).
    gaps = [other[1] - box[3], box[1] - other[3]] if upright else [other[0] - box[2]]
    gap = max((g for g in gaps if -_LINE_OVERLAP * size <= g <= _LINE_GAP * size), default=None)
    return None if gap is None else gap / size


def _lines(runs: list[Run], upright: frozenset[int]) -> list[Run]:
    """Ghép các đối tượng chữ liền nhau (theo thứ tự luồng nội dung) của cùng một dòng thành một dòng như OCR đọc.

    Trình in PDF từ trình duyệt/SVG và nhiều phần mềm CAD ghi **mỗi glyph hay mỗi mảnh chữ một đối tượng** (`H` `Ồ`
    `S` `Ơ`): để riêng thì luật âm tiết thấy `sâ`, `ÊN` (mảnh của `sân`, `TIÊN`) là chữ mã cũ và bỏ cả trang, và bộ
    đọc tên hình chỉ thấy từng ký tự. Khe lớn hơn `_WORD_GAP` cỡ chữ là dấu cách; dòng không dài quá trần 64 ký tự
    của `TextPx` (cắt thành nhiều dòng thay vì bị bỏ cả dòng).

    Chỉ ghép trên trang **vụn** (ít nhất nửa số đối tượng chữ chỉ có một ký tự): trang CAD ghi mỗi nhãn một đối
    tượng giữ nguyên từng nhãn một dòng (`i=2%` sát `+3.600` vẫn là hai chuỗi cho bộ đọc cốt/độ dốc).
    """
    sizes = [sum(not char.isspace() for char in text) for _, text, box in runs if box is not None]
    if 2 * sizes.count(1) < len(sizes):
        return runs
    groups: list[list[Piece]] = []
    space = False
    for obj, text, box in runs:
        if box is None:  # đối tượng chỉ có khoảng trắng: dấu cách trước mảnh kế
            space = True
            continue
        turned = obj in upright
        gap = None
        if groups and (groups[-1][-1][0] in upright) == turned:
            gap = _next_on_line(groups[-1][-1][2], box, upright=turned)
        if gap is None:
            groups.append([(obj, text, box, False)])
        else:
            groups[-1].append((obj, text, box, space or gap > _WORD_GAP))
            if len(_joined(groups[-1]).strip()) > _LINE_MAX_CHARS:
                # Quá trần: dòng mới bắt đầu từ từ cuối cùng (không cắt giữa từ), hay từ mảnh này nếu cả dòng một từ.
                cut = max((i for i, piece in enumerate(groups[-1]) if piece[3]), default=len(groups[-1]) - 1)
                head, (first, *rest) = groups[-1][:cut], groups[-1][cut:]
                groups[-1:] = [head, [(first[0], first[1], first[2], False), *rest]]
        space = False
    return [(group[0][0], list(_joined(group)), _box(group)) for group in groups]


def _joined(group: list[Piece]) -> str:
    """Chữ của một dòng đã gom: các mảnh nối nhau, dấu cách trước mảnh đánh dấu, khoảng trắng liền nhau gộp một."""
    return " ".join("".join((" " if spaced else "") + "".join(text) for _, text, _, spaced in group).split())


def _box(group: list[Piece]) -> Box:
    """Hộp bao các mảnh của một dòng đã gom."""
    box = group[0][2]
    for _, _, other, _ in group[1:]:
        box = _union(box, other)
    return box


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


def _legacy_word(word: str, *, collisions: bool) -> bool:
    """Từ là chữ mã 8-bit cũ theo luật âm tiết (NHA-51: NO-740, NO-744) hay bảng va chạm (NO-855).

    Đọc thẳng không phải âm tiết Việt mà đọc theo TCVN3 hay VNI thì phải: `cña` (của), `ngoÑo` (ngoẹo), `M·` (Mã),
    `tèt` (tốt); chữ nước ngoài không ra âm tiết Việt ở bảng nào (`Häfele`, `Müller`, `naïve`, `kN·m`) thì giữ.
    Hai cách đọc đều hợp lệ (`Cã` = Có, `Soá` = Số) thì luật chính tả không quyết được: `collisions` bật thì tra
    `LEGACY_PREFERRED` (tần suất đo trên chữ CAD thật, `tools/legacy_collisions.py`); ngoài bảng thì giữ (`toái`).
    Chỉ khi đúng cách viết hoa/thường đang gặp va chạm (`collides`): `DÙNG` đọc TCVN3 vẫn là chính nó, giữ.
    """
    if collisions and word.lower() in LEGACY_PREFERRED and collides(word):
        return True
    return not is_syllable(word) and any(is_syllable(decode_as(word, encoding)) for encoding in ("tcvn3", "vni"))


def _words(text: list[str]) -> list[str]:
    """Từ (NFC) có chữ ngoài ASCII và ít nhất một chữ ASCII: ký hiệu đứng riêng (`Ø`, `© CTY`, `½`) không xét."""
    line = _DIAMETER.sub(" ", unicodedata.normalize("NFC", "".join(text)))
    return [w for w in _WORD.findall(line) if not w.isascii() and any(c.isascii() and c.isalpha() for c in w)]


def _bad_line(text: list[str]) -> bool:
    """Dòng có dấu hiệu chữ mã 8-bit cũ, dù cả trang dưới `_JUNK_RATIO`: một nhãn sai đủ làm sai chuỗi đề xuất.

    Ba luật, không ngưỡng số: cặp `_VNI_MARKS` (`Taàng`; NO-691), glyph không ánh xạ dính chữ cái (NO-641) và
    `_legacy_word` (`PHOØNG`, `nhµ`, `Ñaát`). Hai đầu dòng đệm khoảng trắng để ký tự đầu/cuối có láng giềng.
    Dòng đã có chữ chỉ Unicode viết được (`ư`, `đ`, `ộ`…) thì là chữ Unicode thật: không tra bảng va chạm (NO-855;
    số đo theo chuỗi ở `changes/FIX-NO855.md`, đo theo trang còn nợ NO-892).
    """
    padded = [" ", *text, " "]
    if any(
        char.lower() in _VNI_MARKS.get(prev.lower(), "") or (_unmapped(char) and (prev.isalpha() or nxt.isalpha()))
        for prev, char, nxt in zip(padded, padded[1:], padded[2:], strict=False)
    ):
        return True
    collisions = not has_unicode_vietnamese(unicodedata.normalize("NFC", "".join(text)))
    return any(_legacy_word(word, collisions=collisions) for word in _words(text))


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
                    upright = frozenset() if runs is None else _upright(textpage.raw, count)
                finally:
                    textpage.close()
        finally:
            pdf.close()
    if runs is None:
        _log.warning("pdf_text_too_many_chars", extra={"page": page_index, "count": count})
        return None
    runs = _lines(runs, upright)
    if legacy or not _usable(runs):
        return None
    scale, size = (width_px / width_pt, height_px / height_pt), (width_px, height_px)
    items = tuple(item for item in (_item(run, display, scale, size) for run in runs) if item is not None)
    if len(items) > MAX_TEXTS:
        _log.warning("pdf_text_too_many_runs", extra={"page": page_index, "count": len(items)})
        return None
    return items or None
