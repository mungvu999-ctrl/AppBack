"""Chuỗi dò thang thẳng cho một mặt bằng của đường sản phẩm (NHA-56, đóng NO-869).

Đúng chuỗi đã đo trên 223 mặt bằng truth_v3 (`F:/runs/nha-56-stairs/RESULT.md`, luật R1): xoá chữ có nghĩa →
`find_stairs` → `merge_flights` → giữ ≥ `MIN_TREADS` bậc → `filter_stairs` trên ảnh gốc, giữ `keep`. Dev P 0,64 /
R 0,66, test P 0,80 / R 0,67. Không dùng lớp YOLO `stair`: model sản phẩm (yolo11m-v4-ft-B) cho 0 hộp thang trên
cả 223 mặt bằng nên không xác nhận hay phủ quyết được gì. Không dùng quạt cong: 15 quạt ≥ 5 bậc, không cái nào trúng.
"""

from collections.abc import Sequence
from typing import Final

import numpy as np
from numpy.typing import NDArray

from packages.domain.drawing_set.cores.detect import MIN_TREADS
from packages.domain.drawing_set.cores.evidence import is_wordy
from packages.vision.stairs.filters import filter_stairs, merge_flights
from packages.vision.stairs.straight import find_stairs
from packages.vision.stairs.types import StairCheck, TextBox

TEXT_PAD_MM: Final = 50.0
"""Lề quanh hộp chữ bị xoá: nét chữ, khung nhãn sát chữ cũng đọc thành bậc (nhân `cores.erase_texts`)."""


def erase_texts(gray: NDArray[np.uint8], texts: Sequence[TextBox], mm_per_px: float) -> NDArray[np.uint8]:
    """Bản sao `gray` với hộp chữ có nghĩa (`is_wordy`) + `TEXT_PAD_MM` tô trắng; số trần (số bậc) giữ nguyên.

    Tên phòng, khối ghi chú xếp dòng đều như bậc thang; số bậc thì nằm ngay trên bậc nên không được xoá.
    """
    out = gray.copy()
    pad = int(TEXT_PAD_MM / mm_per_px)
    for text in texts:
        if is_wordy(text.text):
            x0, y0, x1, y1 = (int(v) for v in text.box)
            out[max(0, y0 - pad) : y1 + pad, max(0, x0 - pad) : x1 + pad] = 255
    return out


def plan_stairs(gray: NDArray[np.uint8], mm_per_px: float, texts: Sequence[TextBox] = ()) -> list[StairCheck]:
    """Ô thang giữ lại trên một mặt bằng (hộp px, điểm `stair_score`), theo luật R1 ở đầu tệp.

    Dò trên ảnh đã xoá chữ, lọc trên ảnh gốc kèm chữ (phép `table` cần chữ). `mm_per_px` sai → `ValueError` từ
    `find_stairs`; không có thang → `[]`.
    """
    wells = merge_flights(find_stairs(erase_texts(gray, texts, mm_per_px), mm_per_px), mm_per_px)
    wells = [w for w in wells if w.n_treads >= MIN_TREADS]
    return [check for check in filter_stairs(gray, mm_per_px, wells, texts) if check.keep]
