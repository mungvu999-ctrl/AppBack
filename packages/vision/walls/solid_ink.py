"""Lấp chỗ mô hình tường bỏ sót trong thân tường tô đặc, theo chính nét mực của trang.

Mô hình hay để thủng lỗ giữa tường dày tô đen. Khối mực đặc mà mô hình đã nhận ra một phần, cùng màu với tường của
trang, là tường cả khối. Lò sưởi, thiết bị, nét bút tay có màu khác nên không bị kéo theo.
"""

from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

__all__ = ["with_solid_ink"]

_PAPER_MIN: Final = 200
"""Sáng từ đây là giấy hay lòng tường rỗng, không phải mực tường."""
_TONE_MAX: Final = 15
"""Mực lệch màu tường của trang quá ngần này mức xám là thứ khác. Đo 200 trang CubiCasa: 30 đã lẫn thêm đồ đạc."""
_ON_INK_MIN: Final = 0.9
"""Phần mặt nạ nằm trên mực tường để tin rằng mô hình bám sát mực trên trang này, nên lỗ trong khối mực là bỏ sót.

Mô hình tô cả cửa sổ, cửa đi là tường thì mặt nạ nằm trên giấy nhiều. Đo 100 căn: mô hình `s1` 0,88-0,98, đạt 99 trang;
`a124` 0,64-0,93, đạt 6 trang (lấp cả trang của nó thì tường trùng hơn nhưng bước dựng thừa phòng, thiếu cửa)."""
_SOLID_RATIO: Final = 0.5
"""Khối đặc: chứa được ô vuông cạnh ≥ nửa bề dày tường; nét mảnh, chữ thì không."""
_SEEN_MIN: Final = 0.3
"""Mô hình phải nhận ra ≥ 30 % khối."""


def _thickness(mask: NDArray[np.bool_]) -> float:
    """Bề dày tường điển hình của mặt nạ (`2 x diện tích / chu vi`), px."""
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    return 2 * np.count_nonzero(mask) / max(1.0, sum(cv2.arcLength(contour, True) for contour in contours))


def with_solid_ink(mask: NDArray[np.bool_], gray: NDArray[np.uint8]) -> NDArray[np.bool_]:
    """Mặt nạ thêm trọn các khối mực đặc mà nó đã phủ một phần.

    Không có mực tường nào, hay mặt nạ không bám sát mực (`_ON_INK_MIN`) → nguyên mặt nạ.
    """
    ink = gray[mask & (gray < _PAPER_MIN)]
    if ink.size == 0:
        return mask
    same = np.abs(gray.astype(np.int16) - float(np.median(ink))) <= _TONE_MAX
    if float(same[mask].mean()) < _ON_INK_MIN:
        return mask
    side = max(3, round(_SOLID_RATIO * _thickness(mask)) | 1)  # cạnh lẻ: ô chẵn không có tâm, khối ra lệch 1 px
    solid = cv2.morphologyEx(same.astype(np.uint8), cv2.MORPH_OPEN, np.ones((side, side), np.uint8))
    count, found, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
    labels = np.asarray(found, np.int32)
    seen = np.bincount(labels[mask], minlength=count) >= _SEEN_MIN * stats[:, cv2.CC_STAT_AREA]
    seen[0] = False
    return np.asarray(mask | seen[labels], np.bool_)
