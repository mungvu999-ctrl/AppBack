"""Nhãn phòng OCR → công năng (`usage`) và tên có dấu, gương `roomNameKey` của FE.

Tên chỉ lấy từ `ROOM_USAGE_NAMES` (bộ tên `registry.ts:418-427` mà RoomLabelReview chuẩn hoá
về) hay `_OTHER_NAMES` (phòng ngoài chín công năng), không bao giờ chép chữ OCR (BE-00 §10,
khối [7]). Nhãn không nhận ra → `None`, người gọi lùi về `other` qua `name_rooms` (K8).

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
        "livingRoom": ("phong khach", "p khach", "pk", "khach", "sinh hoat chung", "sinh hoat", "phong sinh hoat"),
        "bedroom": ("phong ngu", "p ngu", "pn", "ngu", "phong con", "master", "giup viec"),
        "kitchen": ("bep", "nha bep", "phong bep", "bep an", "phong an"),
        "bathroom": ("ve sinh", "wc", "vs", "toilet", "tam", "phong tam", "p tam"),
        "corridor": ("hanh lang", "sanh", "loi di", "tien sanh"),
        "stairwell": ("cau thang", "thang bo", "buong thang", "thang"),
        "utility": ("ky thuat", "phong ky thuat", "kho", "gen", "thay do", "phong thay do", "giat"),
        "loggia": ("lo gia", "loggia", "ban cong", "loggu", "san phoi", "giat phoi"),
    }
)
_OTHER_NAMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "tho": "phòng thờ",
        "lam viec": "phòng làm việc",
        "thu vien": "thư viện",
        "giai tri": "phòng giải trí",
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
_ROOF_TERRACE: Final = re.compile(r"san ?thu\S{1,3}ng\b(?! mai\b)")
"""Sân thượng đứng đầu nhãn → `loggia` mang tên thật: ngoài trời nên không lợp mái, trang 3D thay tường bao bằng lan
can. "ƯỢ" hay bị OCR đọc thành 1-3 ký tự khác ("thurong", "thu'ong", "thupong"); "sàn thương mại" là sàn trong nhà."""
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
"""Dòng tiêu đề bản vẽ ("APARTMENT PLAN 2BEDROOMS-61M2"): chứa một chữ trên hay > 4 từ thì không là tên phòng."""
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
_GLUED_NUMBER: Final = re.compile(r"(?<=[^\W\d_])(?=\d)")
"""Chỗ số dính sau chữ ("WC02", "NGU01"): chèn khoảng trắng để tách số thứ tự."""
_PREFIXES: Final = frozenset({"p", "ph", "phong"})
_FUZZY_WORDS: Final = frozenset({"ngu", "bep", "khach", "master", "sanh"})
"""Chữ một từ được khớp gần đúng: ít gần chữ thường của bản vẽ. Khoá khác chỉ khớp nguyên: "tam" gần "tim"
(tim tường), "thang" gần "thong" (thông thuỷ) và "tang" (tầng), "kho" gần "khu"."""
_NOT_LABELS: Final = frozenset({"phong khac", "phong chua ro ten", "da nang"})
"""Không phải nhãn: tên do `name_rooms` sinh cho `other` (nay và trước: "phòng khác" gần "phong khach" một ký tự), và
thành phố Đà Nẵng ở khung tên (phòng đa năng phải có tiền tố phòng/P)."""
_NOTE_PHRASES: Final = ("giat cap", "may giat")
"""Ghi chú có chữ "giat" mà không phải phòng giặt: giật cấp (sàn, trần, sân), máy giặt. Bỏ ở mọi vị trí trong nhãn."""
_DRYING_JOINT: Final = re.compile(r"\s*[+&,]\s*(?=ph[oơ]i\b)", re.IGNORECASE)
"""Dấu ghép trong "giặt, phơi", "giặt + phơi": một nhãn lô gia, không phải hai phòng."""
_COMBINING_MARKS: Final = re.compile(f"[{chr(0x0300)}-{chr(0x036F)}]")  # U+0300-U+036F như FE (gateway.ts:995)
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
    "tam"); tên một chữ bắt buộc có tiền tố ("xay tho", "tap ket" là ghi chú)."""
    words = key.replace("'", "").split()  # OCR đọc dấu móc của ơ, ư thành nháy: "PHONG THO'"
    prefixed = bool(words) and words[0] in _PREFIXES
    rest = words[1:] if prefixed else words
    for name_key, name in _OTHER_NAMES.items():
        size = len(name_key.split())
        if rest[:size] == name_key.split() and (prefixed or size > 1):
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

    1. khoá nhiều chữ là đầu của nhãn ("phong ngu master", "phong con gai"); sân có chữ giặt là chỗ phơi ngoài trời;
       chữ đầu là nguyên một khoá và cả cụm không cách khoá nào 1 chữ ("sanh noi" là sảnh dù gần "san phoi" 2 chữ,
       nhưng "giat pho" vẫn là "giat phoi");
    2. bỏ tiền tố `phong`/`p`/`ph` (cả khi sai 1 chữ), cả cụm còn lại khớp nguyên hay gần đúng một khoá duy nhất:
       sai 1, sai 2 khi cả hai >= 7 chữ ("tehsinh" không là "vesinh"); hai công năng cùng gần → bỏ bước này
       ("ten sinh" gần cả "ve sinh" lẫn "tien sanh");
    3. từng chữ theo thứ tự với khoá một chữ (`_near`), chữ đầu nhận ra được quyết.
    """
    words = key.split()
    for usage, keys in _KEYS.items():
        if any(" " in k and words[: len(k.split())] == k.split() for k in keys):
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


@functools.lru_cache(maxsize=4096)
def match_room_label(text: str) -> RoomLabel | None:
    """Nhãn phòng của chuỗi OCR, hoặc `None` khi không nhận ra.

    Mỗi phần của nhãn ghép (tách ở `+ & ,`) lần lượt: sân thượng (`_ROOF_TERRACE`), khớp nguyên khoá hay khoá bỏ hết
    khoảng trắng, khoá tiếng Anh nguyên từ (`_english_usage`), phòng ngoài chín công năng (`_other_name`), rồi khớp
    gần đúng (`_fuzzy_usage`).
    Dòng tiêu đề bản vẽ ("mặt bằng …", `_TITLE_WORDS`, > `_TITLE_MAX_WORDS` từ) → `None`. Số thứ tự cuối của phần
    khớp được giữ vào tên (`PHONG NGU 1` → `phòng ngủ 1`).
    Hàm thuần, kết quả nhớ đệm: trang lớn lặp lại nhiều chữ giống nhau (số kích thước, tên phòng).
    """
    folded = text.casefold()
    if any(word in folded for word in _TITLE_WORDS) or _key_of(folded).startswith("mat bang "):
        return None
    for part in _PARTS.split(_DRYING_JOINT.sub(" ", unicodedata.normalize("NFC", text))):
        base, ordinal = _split_ordinal(_GLUED_NUMBER.sub(" ", part))
        key = _key_of(base)
        if not key or key in _NOT_LABELS or len(key.split()) > _TITLE_MAX_WORDS:
            continue
        if any(phrase in key for phrase in _NOTE_PHRASES):
            continue
        terrace = "sân thượng" if _ROOF_TERRACE.match(key) else None
        usage = "loggia" if terrace else _USAGE_BY_SQUASHED_KEY.get(key.replace(" ", "")) or _english_usage(key)
        other = terrace or (_other_name(key) if usage is None else None)
        usage = usage or ("other" if other else _fuzzy_usage(key))
        if usage is not None:
            name = other or ROOM_USAGE_NAMES[usage]
            return RoomLabel(usage, name if ordinal is None else f"{name} {ordinal}")
    return None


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
