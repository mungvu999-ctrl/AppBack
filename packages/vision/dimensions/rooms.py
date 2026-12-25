"""Nhãn phòng OCR → công năng (`usage`) và tên có dấu, gương `roomNameKey` của FE.

Tên là tên phòng bản vẽ ghi ("PHÒNG ĂN" → "phòng ăn", PHONG-01) nhưng chỉ ghép từ các bảng có sẵn
(`ROOM_USAGE_NAMES`, `_REAL_NAMES`, `_QUALIFIERS`, `_OTHER_NAMES`), không bao giờ chép chữ OCR (BE-00
§10, khối [7]). `usage` vẫn là một trong chín công năng của FE. Nhãn không nhận ra → `None`, người gọi
lùi về `other` qua `name_rooms` (K8).

OCR đọc bản vẽ căn hộ VN ra chữ không dấu và sai vài ký tự ("PHONG NCU", "LOGOA", "TEN SANH"),
nhãn ghép ("Phòng khách + Bếp ăn") và số dính chữ ("WC02"). Bench căn hộ 27/10/2026: khớp nguyên
khoá chỉ nhận đúng 8/109 phòng. Nên sau khớp nguyên khoá còn khớp gần đúng (`_fuzzy_usage`).
"""

import functools
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

RoomUsage = Literal[
    "livingRoom", "bedroom", "kitchen", "bathroom", "corridor", "stairwell", "utility", "loggia", "other"
]
"""Bằng kiểu `Room.usage` của B3-01 (test chốt hai tập bằng nhau)."""

ROOM_USAGE_NAMES: Final[Mapping[RoomUsage, str]] = MappingProxyType(
    {
        "livingRoom": "phòng khách",
        "bedroom": "phòng ngủ",
        "kitchen": "bếp",
        "bathroom": "phòng tắm",
        "corridor": "hành lang",
        "stairwell": "buồng thang",
        "utility": "phòng kỹ thuật",
        "loggia": "lô gia",
        "other": "phòng chưa rõ tên",
    }
)

_KEYS: Final[Mapping[RoomUsage, tuple[str, ...]]] = MappingProxyType(
    {
        "livingRoom": (
            *("phong khach", "p khach", "pk", "khach", "sinh hoat chung", "sinh hoat", "phong sinh hoat"),
            *("sanh p khach", "sanh phong khach"),
        ),
        "bedroom": ("phong ngu", "p ngu", "pn", "ngu", "phong con", "master", "giup viec"),
        "kitchen": ("bep", "nha bep", "phong bep", "bep an", "phong an", "p an"),
        "bathroom": ("ve sinh", "wc", "vs", "toilet", "tam", "phong tam", "p tam"),
        "corridor": ("hanh lang", "sanh", "loi di", "tien sanh"),
        "stairwell": ("cau thang", "thang bo", "buong thang", "thang"),
        "utility": ("ky thuat", "phong ky thuat", "kho", "gen", "thay do", "phong thay do", "giat"),
        "loggia": ("lo gia", "loggia", "ban cong", "loggu", "san phoi", "giat phoi", "hanh lang lo gia"),
    }
)
DRYING_ROOM: Final = "giặt + phơi"
"""Nhãn "GIẶT + PHƠI" không nói chỗ đó ngoài trời hay trong nhà: `usage` là lô gia, người gọi có tường và cửa sổ của
phòng thì xét lại (`build_rooms`)."""
_REAL_NAME_ROWS: Final[Mapping[RoomUsage, tuple[tuple[str, str], ...]]] = {
    "livingRoom": (
        (r"^sanh p", "sảnh - phòng khách"),
        (r"\bsinh ho\w* gia dinh", "sinh hoạt gia đình"),
        (r"\bsinh ho\w* chung", "sinh hoạt chung"),
        (r"\bsinh ho\w* rieng", "sinh hoạt riêng"),
        (r"\bsinh ho\w* tra\b", "phòng sinh hoạt - trà"),
        (r"\bsinh ho", "phòng sinh hoạt"),
    ),
    "bedroom": ((r"\bgiu\w* ?viec", "phòng giúp việc"), (r"\bngu lam viec\b", "phòng ngủ / làm việc")),
    "kitchen": ((r"\bbep an\b", "bếp ăn"), (r"^(p|phong) an\b|\bdining\b", "phòng ăn")),
    "bathroom": ((r"^wc|\btoilet\b", "WC"), (r"\bve sinh\b|^vs\b", "phòng vệ sinh")),
    "corridor": (
        (r"^sanh sinh ho", "sảnh - sinh hoạt"),
        (r"^ti?en san", "tiền sảnh"),
        (r"^sanh sau kho\b", "sảnh sau + kho"),
        (r"^sanh sau\b", "sảnh sau"),
        (r"^sanh giat\b", "sảnh + giặt"),
        (r"^sanh thang hanh lang\b", "sảnh thang - hành lang"),
        (r"^sanh\b|\bfoyer\b", "sảnh"),
        (r"^loi di\b", "lối đi"),
    ),
    "utility": (
        (r"\bthay", "phòng thay đồ"),
        (r"^kho giat\b", "kho + giặt"),
        (r"^giat kho\b", "giặt + kho"),
        (r"\bgiat say\b", "phòng giặt - sấy"),
        (r"\bgiat\b|\blaundry\b", "phòng giặt"),
        (r"^kho do tho\b", "kho đồ thờ"),
        (r"^kho do\b", "kho đồ"),
        (r"^kho hang\b", "kho hàng"),
        (r"^kho pantry\b", "kho pantry"),
        (r"^kho ky thuat\b", "kho kỹ thuật"),
        (r"\bkho\b|\bstor(e|age)\b", "kho"),
    ),
    "loggia": (
        (r"^hanh lang lo gia\b", "hành lang lô gia"),
        (r"^giat pho[it]?\b", DRYING_ROOM),
        (r"\bpho[it]?\b|^san giat\b", "sân phơi"),
    ),
}
"""Tên thật theo khoá của nhãn, dòng đầu khớp thắng; không dòng nào khớp → `ROOM_USAGE_NAMES`.

"Ban công" giữ tên "lô gia": tên bắt đầu bằng "ban công" làm bước ráp mái bỏ phòng khỏi mái dốc kể cả khi nó lõm vào
thân nhà (`open_air_room`, NO-994), nên đổi tên là đổi hình mái."""
_OTHER_NAMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "nha xe": "nhà xe",
        "gara o to": "nhà xe ô tô",
        "gara": "nhà xe",
        "garage": "nhà xe",
        "khu tho": "khu thờ",
        "gian tho": "gian thờ",
        "cua hang": "cửa hàng",
        "gieng troi": "giếng trời",
        "thong tang": "thông tầng",
        "choi gym": "phòng chơi / gym",
        "tho": "phòng thờ",
        "lam viec": "phòng làm việc",
        "thu vien sinh hoat": "thư viện - sinh hoạt",
        "thu vien": "thư viện",
        "giai tri gia dinh": "phòng giải trí gia đình",
        "giai tri": "phòng giải trí",
        "goc doc": "góc đọc",
        "doc sach": "phòng đọc sách",
        "doc nghi": "phòng đọc - nghỉ",
        "doc": "phòng đọc",
        "thu gian": "phòng thư giãn",
        "da nang": "phòng đa năng",
        "gym": "phòng tập",
        "tap": "phòng tập",
        "tra": "phòng trà",
        "choi": "phòng chơi",
    }
)
"""Phòng trong nhà không thuộc công năng nào → `other` mang tên thật. Không nhận ra thì `build_rooms` đoán theo đồ đạc
và hình dáng: phòng thờ giáp mặt ngoài thành lô gia, và lô gia không có mái (`assembly.roofed_rooms`)."""
_BARE_NAMES: Final = frozenset({"gara", "garage"})
"""Tên một chữ của `_OTHER_NAMES` đủ riêng để khớp không cần tiền tố `phòng`."""
_REAL_NAMES: Final[Mapping[RoomUsage, tuple[tuple[re.Pattern[str], str], ...]]] = MappingProxyType(
    {usage: tuple((re.compile(pattern), name) for pattern, name in rows) for usage, rows in _REAL_NAME_ROWS.items()}
)
_QUALIFIERS: Final[tuple[tuple[re.Pattern[str], str], ...]] = tuple(
    (re.compile(pattern), name)
    for pattern, name in (
        (r"\bmaste?r?\b", "master"),
        (r"\bong ba", "ông bà"),
        (r"\bkha[cg]h\b", "khách"),
        (r"\bchung\b", "chung"),
        (r"\brieng\b", "riêng"),
        (r"\bphu\b", "phụ"),
        (r"\bnoi\b", "nối"),
        (r"\btang\b", "tầng"),
        (r"\bthang\b", "thang"),
        (r"^sanh tum\b", "tum"),
        (r"^sanh trong\b", "trong"),
        (r"\bxe\b", "xe"),
        (r"^wc gv\b|^wc giup viec", "giúp việc"),
        (r"\bcon gai?\b", "con gái"),
        (r"\bcon trai\b", "con trai"),
        (r"^wc p ?n?$", "phòng ngủ"),
        (r"^wc p ?lv$", "phòng làm việc"),
    )
)
_QUALIFIED: Final[frozenset[RoomUsage]] = frozenset({"bedroom", "bathroom", "kitchen", "corridor"})
"""Chữ phân biệt các phòng cùng loại ("WC ÔNG BÀ", "SẢNH PHỤ", "WC P.N 3" = WC của phòng ngủ 3), nối sau tên."""
_OUTDOOR_NAMES: Final[tuple[tuple[re.Pattern[str], str], ...]] = tuple(
    (re.compile(pattern), name)
    for pattern, name in (
        (r"san ?thu\S{1,3}ng vuon\b", "sân thượng vườn"),
        (r"san ?thu\S{1,3}ng pergola\b", "sân thượng - pergola"),
        (r"san ?thu\S{1,3}ng\b(?! mai\b)", "sân thượng"),
        (r"san pergola\b", "sân pergola"),
        (r"san tr\S{0,2}i\b", "sân trời"),
        (r"v\S{1,4}n tren mai\b", "vườn trên mái"),
        (r"mai kinh$", "mái kính"),
    )
)
"""Chỗ ngoài trời đứng đầu nhãn → `loggia` mang tên thật: không lợp mái, trang 3D thay tường bao bằng lan can. "ƯỢ" hay
bị OCR đọc thành 1-3 ký tự khác ("thurong", "thu'ong", "thupong"); "sàn thương mại" là sàn trong nhà."""
_EN_NAMES: Final[tuple[tuple[str, RoomUsage], ...]] = (
    ("master bedroom", "bedroom"),
    ("bedroom", "bedroom"),
    ("kitchen", "kitchen"),
    ("dining", "kitchen"),
    ("living", "livingRoom"),
    ("lounge", "livingRoom"),
    ("bathroom", "bathroom"),
    ("toilet", "bathroom"),
    ("laundry", "utility"),
    ("storage", "utility"),
    ("store", "utility"),
    ("study", "other"),
    ("foyer", "corridor"),
    ("balcony", "loggia"),
    ("terrace", "loggia"),
    ("loggia", "loggia"),
)
_EN_KEYS: Final[tuple[tuple[tuple[str, ...], RoomUsage], ...]] = tuple(
    (tuple(key.split()), usage) for key, usage in _EN_NAMES
)
"""Tên phòng tiếng Anh (B6): khoá ≥ 5 chữ, chỉ khớp nguyên từ, không khớp gần đúng ("store" không gần "stair")."""
_TITLE_WORDS: Final = ("plan", "apartment", "m2", "m²")
_TITLE_MAX_WORDS: Final = 4
"""Dòng tiêu đề bản vẽ ("APARTMENT PLAN 2BEDROOMS-61M2"): chứa một chữ trên hay > 4 từ (không kể tiền tố "phòng") thì
không là tên phòng."""
_USAGE_BY_SQUASHED_KEY: Final[Mapping[str, RoomUsage]] = MappingProxyType(
    {key.replace(" ", ""): usage for usage, keys in _KEYS.items() for key in keys}
)
"""Khoá bỏ hết khoảng trắng → công năng: một bảng phục vụ cả khớp nguyên khoá lẫn `PHONGNGU`."""
_KEY_SPACED: Final[Mapping[str, str]] = MappingProxyType(
    {key.replace(" ", ""): key for keys in _KEYS.values() for key in keys}
)

_ORDINAL: Final = re.compile(r"\s+([0-9]+)\Z")
_PARTS: Final = re.compile(r"[+&,]")
"""Nhãn ghép "khách + bếp", "khách, bếp & ăn": phần đầu nhận ra được quyết công năng."""
_GLUED_NUMBER: Final = re.compile(r"(?<=[^\W\d_])\|?(?=\d)")
"""Chỗ số dính sau chữ ("WC02", "NGU01", OCR thêm vạch "NGU|2"): chèn khoảng trắng để tách số thứ tự."""
_PREFIXES: Final = frozenset({"p", "ph", "phong"})
_FUZZY_WORDS: Final = frozenset({"ngu", "bep", "khach", "master", "sanh"})
"""Chữ một từ được khớp gần đúng: ít gần chữ thường của bản vẽ. Khoá khác chỉ khớp nguyên: "tam" gần "tim"
(tim tường), "thang" gần "thong" (thông thuỷ) và "tang" (tầng), "kho" gần "khu"."""
_NOT_LABELS: Final = frozenset({"phong khac", "phong chua ro ten", "da nang"})
"""Không phải nhãn: tên do `name_rooms` sinh cho `other` (nay và trước: "phòng khác" gần "phong khach" một ký tự), và
thành phố Đà Nẵng ở khung tên (phòng đa năng phải có tiền tố phòng/P)."""
_NOTE_PHRASES: Final = ("giat cap", "may giat", "tam nang", "gian phoi")
"""Ghi chú có chữ của phòng mà không phải phòng: giật cấp (sàn, trần, sân), máy giặt, ghế tắm nắng, giàn phơi (đặt
trong sân phơi). Bỏ ở mọi vị trí."""
_MISREAD_I: Final = re.compile(
    r"(?<=\b[pc]ho)[1l|]\b|(?<=\bg)[1l|](?=[aă]t\b)|(?<=\bgia)[1l|](?= tr)|(?<=\bma)[1l|]\b", re.IGNORECASE
)
"""OCR đọc I thành 1/l: "SAN PHO1", "P. CHOl / GYM", "GlAT", "GIAl TRI", "MA1 KINH"."""
_GLUED_WC: Final = re.compile(r"^(?:wc|w[gq](?=rieng|chung|khach))(?=[a-z]{3})|^(?:w[oqd0]|v[vw]c)\b ?")
"""Chữ dính sau WC ("WCKHACH", "WGRIENG"), C đọc thành O/Q/D ("WQ RIENG", "WD"), W thành VV/VW ("VVC")."""
_MISREAD_HEAD: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (re.compile(r"^hep\Z"), "bep"),
    (re.compile(r"^f (?=\w)"), "p "),
    (re.compile(r"^[o0] (?=thong tang)"), ""),
)
"""Chữ đầu nhãn đọc sai hay thừa: nhãn một chữ "HẾP" là bếp, "F: LÀM VIỆC" là "P. LÀM VIỆC", "Ô THÔNG TẦNG"."""
_DRYING_JOINT: Final = re.compile(r"\s*[+&,]\s*(?=ph[oơ]i\b)", re.IGNORECASE)
"""Dấu ghép trong "giặt, phơi", "giặt + phơi": một nhãn lô gia, không phải hai phòng."""
_COMBINING_MARKS: Final = re.compile(f"[{chr(0x0300)}-{chr(0x036F)}]")  # U+0300-U+036F như FE (gateway.ts:995)
_ANNOTATION: Final = re.compile(r"\([^)]*\)?")
"""Ghi chú trong ngoặc sau tên ("SÂN PHƠI (CÓ MÁI CHE)") không thuộc tên; cả dòng trong ngoặc "(xuống P. khách)" là lời
chú của phòng khác, không phải tên phòng này."""
_SEPARATORS: Final = re.compile(r"[._:/\-]")
_SPACES: Final = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class RoomLabel:
    """Công năng và tên chuẩn của một phòng."""

    usage: RoomUsage
    name: str


def _split_ordinal(text: str) -> tuple[str, str | None]:
    """Tách số thứ tự cuối (`PHONG NGU 1` → `("phong ngu", "1")`) khỏi chữ đã NFC, casefold, strip."""
    folded = unicodedata.normalize("NFC", text).casefold().strip()
    match = _ORDINAL.search(folded)
    return (folded[: match.start()], match.group(1)) if match else (folded, None)


def _key_of(base: str) -> str:
    """Bỏ dấu (NFD, `đ` → `d`), đổi `[._:/-]` thành khoảng trắng, gom khoảng trắng."""
    bare = _COMBINING_MARKS.sub("", unicodedata.normalize("NFD", base)).replace("đ", "d")
    return _SPACES.sub(" ", _SEPARATORS.sub(" ", bare)).strip()


def room_label_key(text: str) -> str:
    """Khoá so sánh tên phòng, gương `roomNameKey` (roomLabelReviewGateway.ts:1007-1016) thêm NFC và dấu phân cách."""
    return _key_of(_split_ordinal(text)[0])


def _distance(a: str, b: str) -> int:
    """Khoảng cách Levenshtein (chuỗi ngắn: nhãn phòng)."""
    previous = list(range(len(b) + 1))
    for i, char in enumerate(a, start=1):
        current = [i]
        for j, other in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char != other)))
        previous = current
    return previous[-1]


def _near(token: str, key: str) -> bool:
    """`token` là `key` đọc sai; chỉ các chữ đặc trưng `_FUZZY_WORDS`, khoá khác phải khớp nguyên.

    Khoá 3 chữ: cùng ba chữ đầu ("ngui") hay sai 1 giữ chữ đầu ("ncu", "bap"). Khoá 4 chữ: sai 1, cùng chữ đầu.
    Dài hơn: sai 1, hai khi cả hai >= 6 chữ ("mrsfer" là "master"). Chữ < 4 không khớp khoá dài hơn.
    """
    if token == key:
        return True
    if key not in _FUZZY_WORDS:
        return False
    if len(key) == 3:
        return token[:3] == key or (len(token) == 3 and token[0] == key[0] and _distance(token, key) <= 1)
    if len(token) < 4 or (len(key) == 4 and token[0] != key[0]):
        return False
    return _distance(token, key) <= (2 if min(len(token), len(key)) >= 6 else 1)


def _english_usage(key: str) -> RoomUsage | None:
    """Công năng khi nhãn chứa nguyên từ một khoá tiếng Anh (`_EN_KEYS`), khoá đứng trước thắng."""
    words = key.split()
    for key_words, usage in _EN_KEYS:
        size = len(key_words)
        if any(tuple(words[i : i + size]) == key_words for i in range(len(words) - size + 1)):
            return usage
    return None


def _other_name(key: str) -> str | None:
    """Tên trong `_OTHER_NAMES` đứng đầu nhãn, sau tiền tố `phong`/`p`. Chỉ khớp nguyên từ, không gần đúng ("tho" gần
    "tam"); tên một chữ bắt buộc có tiền tố ("xay tho", "tap ket" là ghi chú). Tên nhiều chữ OCR đọc dính liền
    ("THONGTANG") phải khớp cả nhãn."""
    words = key.replace("'", "").split()  # OCR đọc dấu móc của ơ, ư thành nháy: "PHONG THO'"
    prefixed = bool(words) and words[0] in _PREFIXES
    rest = words[1:] if prefixed else words
    for name_key, name in _OTHER_NAMES.items():
        size = len(name_key.split())
        glued = size > 1 and rest == [name_key.replace(" ", "")]
        if glued or (rest[:size] == name_key.split() and (prefixed or size > 1 or name_key in _BARE_NAMES)):
            return name
    return None


def _close_usages(squashed: str, limit: int) -> set[RoomUsage]:
    """Công năng của các khoá ≥ 5 chữ cách cụm `squashed` (≥ 4 chữ) tối đa 1, hay `limit` khi cả hai ≥ 7 chữ."""
    if len(squashed) < 4:
        return set()
    return {
        usage
        for k, usage in _USAGE_BY_SQUASHED_KEY.items()
        if len(k) >= 5 and _distance(squashed, k) <= (limit if min(len(squashed), len(k)) >= 7 else 1)
    }


def _fuzzy_usage(key: str) -> RoomUsage | None:
    """Công năng của khoá không khớp nguyên, lần lượt:

    1. khoá nhiều chữ là đầu của nhãn, sau tiền tố nếu có ("phong ngu master", "p sinh hoat tra"); sân có chữ
       giặt là chỗ phơi ngoài trời;
       chữ đầu là nguyên một khoá và cả cụm không cách khoá nào 1 chữ ("sanh noi" là sảnh dù gần "san phoi" 2 chữ,
       nhưng "giat pho" vẫn là "giat phoi");
    2. bỏ tiền tố `phong`/`p`/`ph` (cả khi sai 1 chữ), cả cụm còn lại khớp nguyên hay gần đúng một khoá duy nhất:
       sai 1, sai 2 khi cả hai >= 7 chữ ("tehsinh" không là "vesinh"); hai công năng cùng gần → bỏ bước này
       ("ten sinh" gần cả "ve sinh" lẫn "tien sanh");
    3. từng chữ theo thứ tự với khoá một chữ (`_near`), chữ đầu nhận ra được quyết.
    """
    words = key.split()
    for usage, keys in _KEYS.items():
        if any(
            " " in k and words[at : at + len(k.split())] == k.split()
            for k in keys
            for at in range(1 + (words[0] in _PREFIXES))
        ):
            return usage
    if words[0] == "san" and "giat" in words:
        return "loggia"
    if _KEY_SPACED.get(words[0]) == words[0] and not _close_usages("".join(words), 1):
        return _USAGE_BY_SQUASHED_KEY[words[0]]
    if len(words) > 1 and (words[0] in _PREFIXES or _distance(words[0], "phong") <= 1):
        words = words[1:]
    squashed = "".join(words)
    if squashed in _USAGE_BY_SQUASHED_KEY:
        return _USAGE_BY_SQUASHED_KEY[squashed]
    close = _close_usages(squashed, 2)
    if len(close) == 1:
        return close.pop()
    for word in words:
        for k, usage in _USAGE_BY_SQUASHED_KEY.items():
            if " " not in _KEY_SPACED[k] and _near(word, k):
                return usage
    return None


def _real_name(key: str, usage: RoomUsage) -> str:
    """Tên phòng bản vẽ ghi cho nhãn khoá `key` công năng `usage`: `_REAL_NAMES` rồi chữ phân biệt (`_QUALIFIERS`)."""
    rows = _REAL_NAMES.get(usage, ())
    name = next((name for pattern, name in rows if pattern.search(key)), ROOM_USAGE_NAMES[usage])
    if usage not in _QUALIFIED:
        return name
    qualifier = next((word for pattern, word in _QUALIFIERS if pattern.search(key)), None)
    return name if qualifier is None or qualifier in name.split() else f"{name} {qualifier}"


def _part_label(part: str) -> RoomLabel | None:
    """Nhãn của một phần nhãn ghép: chỗ ngoài trời (`_OUTDOOR_NAMES`), khớp nguyên khoá hay khoá bỏ hết khoảng trắng,
    khoá tiếng Anh nguyên từ (`_english_usage`), phòng ngoài chín công năng (`_other_name`), rồi khớp gần đúng
    (`_fuzzy_usage`). Số thứ tự cuối giữ vào tên."""
    base, ordinal = _split_ordinal(_GLUED_NUMBER.sub(" ", _MISREAD_I.sub("i", part)))
    key = _GLUED_WC.sub("wc ", _key_of(base))
    for pattern, right in _MISREAD_HEAD:
        key = pattern.sub(right, key)
    words = key.split()
    if not key or key in _NOT_LABELS or len(words) - (words[0] in _PREFIXES) > _TITLE_MAX_WORDS:
        return None
    if any(phrase in key for phrase in _NOTE_PHRASES):
        return None
    outdoor = next((name for pattern, name in _OUTDOOR_NAMES if pattern.match(key)), None)
    usage = "loggia" if outdoor else _USAGE_BY_SQUASHED_KEY.get(key.replace(" ", "")) or _english_usage(key)
    other = outdoor or (_other_name(key) if usage is None else None)
    usage = usage or ("other" if other else _fuzzy_usage(key))
    if usage is None:
        return None
    name = other or _real_name(key, usage)
    return RoomLabel(usage, name if ordinal is None else f"{name} {ordinal}")


@functools.lru_cache(maxsize=4096)
def match_room_label(text: str) -> RoomLabel | None:
    """Nhãn phòng của chuỗi OCR, hoặc `None` khi không nhận ra.

    Nhãn ghép (tách ở `+ & ,`): phần đầu nhận ra được quyết công năng, các phần sau nhận ra được nối vào tên, bỏ chữ
    "phòng" ("BẾP PHỤ + GIẶT" → "bếp phụ + giặt"). Dòng tiêu đề bản vẽ ("mặt bằng …", `_TITLE_WORDS`,
    > `_TITLE_MAX_WORDS` từ) → `None`. Hàm thuần, kết quả nhớ đệm: trang lớn lặp lại nhiều chữ giống nhau.
    """
    text = _ANNOTATION.sub("", unicodedata.normalize("NFC", text))
    folded = text.casefold()
    if any(word in folded for word in _TITLE_WORDS) or _key_of(folded).startswith("mat bang "):
        return None
    first: RoomLabel | None = None
    names: list[str] = []
    for part in _PARTS.split(_DRYING_JOINT.sub(" ", text)):
        label = _part_label(part)
        if first is None:
            first = label
            names = [] if label is None else [label.name]
        elif label is not None:
            names.append(label.name.removeprefix("phòng "))
        elif _key_of(part.casefold()) == "an":
            names.append("ăn")
    return None if first is None else RoomLabel(first.usage, " + ".join(names))


def name_rooms(labels: Sequence[RoomLabel | None]) -> tuple[RoomLabel, ...]:
    """Đặt tên cho mọi phòng, giữ thứ tự; tên trùng thêm ` n` nhỏ nhất (từ 2) chưa dùng.

    `None` → `other` tên `phòng chưa rõ tên` (rồi `phòng chưa rõ tên 2`…; bench-3d: "phòng 7" đọc như tên phòng
    thật). Tên `phòng ngủ` hai lần → `phòng ngủ`, `phòng ngủ 2`.
    """
    used: set[str] = set()
    next_suffix: dict[str, int] = {}
    named: list[RoomLabel] = []
    for label in labels:
        label = label or RoomLabel("other", ROOM_USAGE_NAMES["other"])
        name, suffix = label.name, next_suffix.get(label.name, 2)
        while name in used:
            name, suffix = f"{label.name} {suffix}", suffix + 1
        next_suffix[label.name] = suffix
        used.add(name)
        named.append(RoomLabel(label.usage, name))
    return tuple(named)
