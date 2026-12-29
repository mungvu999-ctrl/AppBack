"""Diện tích ghi trên bản vẽ ("S = 27,6 m²"): đọc số và ghép với tên phòng ngay trên nó."""

import re
from collections.abc import Sequence
from typing import Final

from packages.ml_contracts.artifacts import BoxPx, TextPx

_AREA_NOTE: Final = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m2|m²|㎡)", re.IGNORECASE)
_AREA_SIGNS: Final = frozenset({"", "s", "dt"})
_SIGNED_NOTE: Final = re.compile(r"\s*(?:S|DT)\s*[=:]\s*(\d{1,3}[.,]\d{1,2})\s*m\S{0,2}\s*", re.IGNORECASE)
"""Dòng "S = 18,6 m²" mà OCR đọc hỏng số mũ ("m", "m?", "ma"): ký hiệu S/DT đứng đầu đủ nói đây là diện tích."""
_COMMA_LOST_M2: Final = 100.0
"""Số tròn ≥ 100 trên tờ mà mọi dòng diện tích khác có số lẻ là OCR đánh rơi dấu phẩy ("S = 248 m²" của 24,8)."""
_BELOW: Final = 1.5
"""Dòng diện tích nằm dưới tên phòng, khe ≤ 1,5 lần cao chữ (được chồng nửa chữ: hộp OCR rộng hơn chữ)."""


def area_values(text: str) -> list[float]:
    """Mọi số "N m²" (N ≤ 3 chữ số phần nguyên) trong một chuỗi OCR, theo thứ tự."""
    return [float(value.replace(",", ".")) for value in _AREA_NOTE.findall(text)]


def printed_areas(texts: Sequence[TextPx]) -> list[tuple[float, BoxPx] | None]:
    """Với mỗi chữ: diện tích (m²) và hộp của dòng "N m²" gần nhất ngay dưới nó (chữ dọc: cạnh nó), không có → `None`.

    Dòng chỉ được có một số và ký hiệu diện tích (S, DT): hai số thì không biết số nào của phòng nào, "(khách + ăn +
    hành lang 50,5 m²)" là tổng nhiều phòng. Tâm dòng phải nằm trong bề
    ngang của tên, nới một cao chữ mỗi bên.
    """
    notes = [(t.box, m2) for t in texts if (m2 := _note_value(t.text)) > 0]
    if any(m2 % 1 for _, m2 in notes) and all(m2 % 1 or m2 >= _COMMA_LOST_M2 for _, m2 in notes):
        notes = [(box, m2 / 10 if m2 >= _COMMA_LOST_M2 else m2) for box, m2 in notes]
    return [_note_below(t.box, notes) for t in texts]


def _note_value(text: str) -> float:
    """Diện tích (m²) khi `text` chỉ là một dòng diện tích, không thì 0."""
    signed = _SIGNED_NOTE.fullmatch(text)
    values = [float(signed[1].replace(",", "."))] if signed else area_values(text)
    rest = "" if signed else "".join(filter(str.isalpha, _AREA_NOTE.sub("", text))).casefold()
    return values[0] if len(values) == 1 and rest in _AREA_SIGNS else 0.0


def _note_below(name: BoxPx, notes: Sequence[tuple[BoxPx, float]]) -> tuple[float, BoxPx] | None:
    """Dòng diện tích trong `notes` ngay dưới hộp tên `name`; tên viết dọc thì "dưới" là bên phải hay bên trái nó."""
    height = min(name.y_max - name.y_min, name.x_max - name.x_min)
    below = [(box.y_min - name.y_max, m2, box) for box, m2 in notes if _under(name, box, height)]
    if not below and _upright(name):
        turned = _turned(name)
        for box, m2 in notes:
            side = _turned(box)
            gap = max(side.y_min - turned.y_max, turned.y_min - side.y_max)
            if _upright(box) and -height / 2 <= gap <= _BELOW * height and _beside(turned, side, height):
                below.append((gap, m2, box))
    if not below:
        return None
    _, m2, box = min(below, key=lambda item: item[0])
    return m2, box


def _under(name: BoxPx, box: BoxPx, height: float) -> bool:
    """`box` nằm ngay dưới `name`."""
    return -height / 2 <= box.y_min - name.y_max <= _BELOW * height and _beside(name, box, height)


def _beside(name: BoxPx, box: BoxPx, height: float) -> bool:
    """Tâm `box` nằm trong bề ngang của `name` nới `height` mỗi bên."""
    return name.x_min - height <= (box.x_min + box.x_max) / 2 <= name.x_max + height


def _upright(box: BoxPx) -> bool:
    """Chữ viết dọc: hộp cao hơn rộng."""
    return box.y_max - box.y_min > box.x_max - box.x_min


def _turned(box: BoxPx) -> BoxPx:
    """Hộp đổi hai trục cho nhau: chữ dọc thành chữ ngang."""
    return BoxPx(x_min=box.y_min, y_min=box.x_min, x_max=box.y_max, y_max=box.x_max)
