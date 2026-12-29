"""Vẻ ngoài của ngôi nhà đọc từ hồ sơ: chữ OCR các tờ + màu trên ảnh phối cảnh (MAU-01).

Chữ cho biết loại (ngói hay mái bằng, lan can kính hay sắt, cửa gỗ hay nhôm đen, ốp đá tầng 1) và tên màu; ảnh cho màu
thật. Ghép: màu lấy của ảnh, chữ bù chỗ ảnh thiếu; riêng màu mái của ảnh chỉ tin khi chữ có nói tới ngói, vì ảnh nhà
mái bằng cho thấy trần gỗ chìa ra chứ không phải mái. Không có gì chắc thì không có khoá đó, không đoán.

Kết quả là dict khoá camelCase (lưu JSONB `drawing_sets.appearance`, ra dây ở N5 `documentLook`). Hàm thuần.
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any, Final

from packages.domain.drawing_set.titles import fold

__all__ = ["WOOD_MIN_SHARE", "house_look", "text_look"]

WOOD_MIN_SHARE: Final = 0.06
"""Gỗ chiếm dưới 6 % thân nhà trên ảnh là cửa ra vào hay bóng nắng, không phải vật liệu điểm nhấn."""
_REPEATED: Final = 2
"""Vật liệu mặt ngoài được ghi ở nhiều tờ (mặt bằng, mặt đứng, bảng cửa); một lần thường là chi tiết trong nhà."""

# Chữ đã `fold`: hoa, không dấu. OCR hay đọc "Ô" thành 6, "Đ" thành T: các lớp [O6], [DT] là để nhận chúng.
_COLOURS: Final[tuple[tuple[str, str], ...]] = (
    (r"XAM [DT]EN", "#45474a"),
    (r"XAM THAN", "#4b5563"),
    (r"NAU TRO", "#6a5a54"),
    (r"NAU XAM", "#6b5d52"),
    (r"NAU SAM", "#5a3a26"),
    (r"(?:NUNG )?D[O6]\b", "#a85a3c"),
    (r"XAM", "#7b7d80"),
    (r"NAU", "#7a4e36"),
    (r"TRANG", "#efece4"),
    (r"KEM", "#eadfc8"),
    (r"VANG", "#dcb46a"),
)
"""Tên màu → màu, cụm dài trước; màu là trung bình của vật liệu thường gọi bằng tên ấy ngoài nắng."""
_ANY_COLOUR: Final = "|".join(f"(?:{word})" for word, _ in _COLOURS)
_TILED: Final = re.compile(r"\bNGOI\b|MANSARD|MAI THAI")
_ROOF: Final = re.compile(rf"\b(?:NGOI|TON SEAM)\b.{{0,18}}?({_ANY_COLOUR})")
_WALL: Final = re.compile(rf"\bSON (?:GIA DA )?({_ANY_COLOUR})")
_WOOD: Final = re.compile(r"\bG[O6] (NAU SAM|NAU)")
_BASE: Final = (
    ("stone", re.compile(rf"\b[OB6]*P DA (?!CHAN)(?:.{{0,10}}?({_ANY_COLOUR}))?"), "#55514d"),
    ("concrete", re.compile(rf"\bBE TONG (?:TRAN|GIA)\b(?:.{{0,8}}?({_ANY_COLOUR}))?"), "#9a9893"),
)
_GROUND: Final = re.compile(r"\b(?:[TL]?ANG 1|TRET)\b")
"""Chỉ dòng nêu tầng trệt mới là ốp chân nhà; "cột ốp bê tông giả" không phải cả mặt tường."""
_SHUTTERS: Final = re.compile(r"\bCHOP G[O6]")
_SLATS: Final = re.compile(r"\bLAM G[O6]\b|^[O6]P G[O6]\b")
_FRAMES: Final = (
    ("dark", re.compile(r"KHUNG (?:THEP )?DEN")),
    ("white", re.compile(r"KHUNG TRANG")),
    ("wood", re.compile(r"\bG[O6A][ -]*(?:PANO )?KINH|\bG[O6] TEAK")),
)
_RAILS: Final = r"(?:BAN CONG|LAN CAN|LO GIA)"
_RAILINGS: Final = (
    ("baluster", re.compile(r"\bCON T?I[EO]N")),
    ("wood", re.compile(rf"{_RAILS} G[O6]")),
    ("glass", re.compile(rf"{_RAILS} KINH")),
    ("iron", re.compile(rf"{_RAILS} SAT")),
)
_STYLES: Final = (
    ("dong-duong", re.compile(r"DONG DUONG|INDOCHINE|HIEN VOM")),
    ("sang-trong-toi", re.compile(r"TAN CO DIEN|MANSARD")),
    ("go-am", re.compile(r"\bBALI?\b|\bBAL1|NHIET DOI|TROPICAL|NONG THON|MAI THAI")),
    ("hien-dai-sang", re.compile(r"HIEN DA[IL1]|MAI BANG|TOI GIAN|BE TONG TRAN|MINIMAL")),
)
"""Luật xếp theo độ đặc trưng: nhà Đông Dương hay Mansard cũng có thể ghi "mái bằng" ở tờ nào đó."""


def _colour_of(words: str) -> str:
    """Màu của cụm tên màu đã khớp `_ANY_COLOUR`."""
    return next(colour for word, colour in _COLOURS if re.match(word, words))


def _named_colour(pattern: re.Pattern[str], lines: Sequence[str]) -> str | None:
    """Màu được ghi nhiều nhất sau vật liệu của `pattern`; không dòng nào nêu màu → `None`."""
    votes = Counter(_colour_of(match[1]) for line in lines if (match := pattern.search(line)))
    return votes.most_common(1)[0][0] if votes else None


def _most(options: Iterable[tuple[str, re.Pattern[str]]], lines: Sequence[str]) -> str | None:
    """Lựa chọn khớp nhiều dòng nhất (hoà: cái khai trước); không dòng nào → `None`."""
    votes = [(sum(1 for line in lines if pattern.search(line)), name) for name, pattern in options]
    best = max(votes, key=lambda vote: vote[0])
    return best[1] if best[0] else None


def _base(lines: Sequence[str]) -> dict[str, str]:
    """Vật liệu ốp mặt ngoài tầng trệt và màu của nó; không ghi → rỗng."""
    for material, pattern, colour in _BASE:
        found = [match for line in lines if _GROUND.search(line) and (match := pattern.search(line))]
        if found:
            named = next((_colour_of(match[1]) for match in found if match[1]), colour)
            return {"baseMaterial": material, "baseColor": named}
    return {}


def text_look(texts: Iterable[str]) -> dict[str, Any]:
    """Vẻ ngoài chỉ từ chữ OCR; khoá vắng = hồ sơ không ghi. Dòng ghi chú chuẩn có ở mọi bộ (ký hiệu ốp đá chân
    tường, sàn gỗ/ốp gỗ) không khớp mẫu nào ở đây."""
    lines = [line for text in texts if (line := fold(text)) and "SAN GO" not in line]
    look: dict[str, Any] = {
        "style": next((style for style, words in _STYLES if any(words.search(line) for line in lines)), None),
        "roofColor": _named_colour(_ROOF, lines),
        "wallColor": _named_colour(_WALL, lines),
        "woodColor": _named_colour(_WOOD, lines),
        "frame": _most(_FRAMES, lines),
        "railing": _most(_RAILINGS, lines),
        **_base(lines),
    }
    for key, pattern in (("shutters", _SHUTTERS), ("woodSlats", _SLATS)):
        if sum(1 for line in lines if pattern.search(line)) >= _REPEATED:
            look[key] = True
    return {key: value for key, value in look.items() if value is not None}


def house_look(texts: Sequence[str], photo: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ghép chữ với màu ảnh `photo` (trường của `PhotoColours`); không có gì → `None`.

    `source` nói kết quả tới từ đâu (`image`, `text`, `both`) để màn hình ghi rõ cho người dùng.
    """
    look = text_look(texts)
    if photo is None:
        return {**look, "source": "text"} if look else None
    tiled = not texts or any(_TILED.search(fold(text)) for text in texts)
    source = "both" if look else "image"
    look |= {"wallColor": photo["wall"], "wallMaterial": photo["wall_kind"]}
    if look.get("baseMaterial") == look["wallMaterial"]:  # cả nhà một chất: màu ảnh đúng hơn màu gọi tên
        del look["baseMaterial"], look["baseColor"]
    if tiled and photo["roof"] is not None:
        look["roofColor"] = photo["roof"]
    if photo["wood"] is not None and photo["wood_share"] >= WOOD_MIN_SHARE:
        look.setdefault("woodColor", photo["wood"])
    return {**look, "source": source}
