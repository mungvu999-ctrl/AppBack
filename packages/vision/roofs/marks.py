"""Cốt và độ dốc ghi ở các hình khác của bộ (mặt đứng, mặt cắt), để đối chiếu với số đọc trên tờ mái (MAI-02).

Mỗi con số trên tờ mái chỉ ghi một lần nên OCR sai một chữ số là không có gì để so. Mặt đứng và mặt cắt ghi lại cốt đỉnh
mái, mép mái và độ dốc nhiều lần, nên một trị số đọc được từ hai lần trở lên ở đó coi là thật.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from packages.domain.drawing_set.levels import parse_level
from packages.domain.drawing_set.titles import fold

__all__ = ["NO_MARKS", "HouseMarks", "house_marks", "misread"]

_LEVEL: Final = re.compile(r"[+-]\s?\d{1,2}[.,]\d{3}(?!\d)")
_DEGREES: Final = re.compile(r"(?<![\d.,])(\d{1,2}(?:[.,]\d)?)\s*[°º]")
_ROOF: Final = re.compile(r"\bMAI|\bNGOI\b|\bLOP\b")
_TWICE: Final = 2
_METRE: Final = 1000


@dataclass(frozen=True, slots=True)
class HouseMarks:
    """Cốt (mm) đọc được ít nhất hai lần và độ dốc mái (độ) ghi trên mặt đứng, mặt cắt; rỗng khi bộ không có."""

    levels: tuple[float, ...] = ()
    degrees: tuple[float, ...] = ()


NO_MARKS: Final = HouseMarks()


def house_marks(texts: Iterable[str]) -> HouseMarks:
    """Gom từ mọi dòng chữ của các hình mặt đứng, mặt cắt. Cốt âm và ±0.000 bỏ: không mái nào ở đó."""
    seen: Counter[float] = Counter()
    degrees: set[float] = set()
    for text in texts:
        for found in _LEVEL.finditer(text):
            value = parse_level(found[0])
            if value is not None and value > 0:
                seen[round(value * _METRE)] += 1
        if _ROOF.search(fold(text)):
            degrees |= {float(found[1].replace(",", ".")) for found in _DEGREES.finditer(text)}
    return HouseMarks(
        tuple(sorted(float(level) for level, times in seen.items() if times >= _TWICE)), tuple(sorted(degrees))
    )


def misread(text: str, value: float, tolerance: float) -> bool:
    """`text` (số thập phân OCR đọc ra) là `value` bị đọc sai đúng một ký tự: đổi một chữ số, mất chữ số đầu hay cuối
    phần nguyên, hay thừa dấu chấm ("60" → "6.0"). `tolerance` cùng đơn vị với `value`."""
    whole, _, rest = text.partition(".")
    tail = f".{rest}" if rest else ""
    forms = {text[:k] + digit + text[k + 1 :] for k, char in enumerate(text) if char != "." for digit in "0123456789"}
    forms |= {f"{digit}{whole}{tail}" for digit in "123456789"} | {f"{whole}{digit}{tail}" for digit in "0123456789"}
    forms.add(whole + rest)
    return any(abs(float(form) - value) <= tolerance for form in forms)
