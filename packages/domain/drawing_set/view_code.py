"""Mã hình trong tên hình (NHA-13, thiết kế §2.A mục 3): `A-A`, `1-1` của mặt cắt, `TRỤC 1-5` của mặt đứng.

Mã là chỗ nối giữa ký hiệu cắt trên mặt bằng và hình mặt cắt, và là tên ngắn để người duyệt phân biệt các mặt
cắt của cùng bộ. Chỉ đọc chữ: tên đi qua `fold` (VNI/TCVN3, bỏ dấu, hoa) nên `mÆt c¾t a - a` cũng ra `A-A`.
Nhận nhầm tệ hơn bỏ sót: mã cắt phải là **cặp trùng nhau** (một chữ cái hay một-hai chữ số), khoảng trục phải có
từ `TRỤC`/`GRID`/`AXIS` đứng ngay trước; cặp dính dấu `-` `/` `.` `:` hay chữ khác (ngày tháng, số tờ `KT-01`,
tỉ lệ `1/50`) bị bỏ, cặp đứng ngay sau từ tỉ lệ hay ngày (`TL 1-1`, `NGÀY 11-11`) cũng bỏ.
"""

import re
from typing import Final

from packages.domain.drawing_set.titles import fold

__all__ = ["view_code"]

_DASHES: Final = str.maketrans({"\N{EN DASH}": "-", "\N{EM DASH}": "-"})
"""`fold` đổi ký tự ngoài ASCII thành khoảng trắng: gạch dài phải về `-` trước đó."""
_PAIR: Final = r"(?<![\w/.:-])([A-Z]|\d{1,2}) ?- ?([A-Z]|\d{1,2})(?![\w/.:-])"
_AXIS: Final = re.compile(rf"\b(?:TRUC|GRID|AXIS) {_PAIR}")
_CUT: Final = re.compile(_PAIR)
_NOT_CODE_BEFORE: Final = re.compile(r"\b(?:TL|TI LE|TY LE|SCALE|NGAY|DATE) ?:? ?$")
"""Cặp đứng ngay sau từ tỉ lệ hay ngày (`TL 1-1`, `NGÀY 11-11`) là số của tỉ lệ/ngày, không phải mã cắt."""


def view_code(title: str) -> str | None:
    """Mã hình của tên `title`: `"TRỤC a-b"` khi có từ trục, ngược lại `"X-X"` cho cặp trùng; không có → `None`.

    Khoảng trục được hai đầu khác nhau (`TRỤC 8-1` là mặt đứng nhìn từ trục 8 về trục 1, khác `TRỤC 1-8`), nên giữ
    nguyên thứ tự. Tên có nhiều cặp thì lấy cặp đầu tiên.
    """
    folded = fold(title.translate(_DASHES))
    if axis := _AXIS.search(folded):
        return f"TRỤC {axis[1]}-{axis[2]}"
    for cut in _CUT.finditer(folded):
        if cut[1] == cut[2] and not _NOT_CODE_BEFORE.search(folded, 0, cut.start()):
            return f"{cut[1]}-{cut[2]}"
    return None
