"""Chuỗi dò thang thẳng cho một mặt bằng của đường sản phẩm (NHA-56, đóng NO-869).

Đúng chuỗi đã đo trên 223 mặt bằng truth_v3 (`F:/runs/nha-56-stairs/RESULT.md`, luật R1): xoá chữ có nghĩa →
`find_stairs` → `merge_flights` → giữ ≥ `MIN_TREADS` bậc → `filter_stairs` trên ảnh gốc, giữ `keep`. Dev P 0,64 /
R 0,66, test P 0,80 / R 0,67. Không dùng lớp YOLO `stair`: model sản phẩm (yolo11m-v4-ft-B) cho 0 hộp thang trên
cả 223 mặt bằng nên không xác nhận hay phủ quyết được gì. Không dùng quạt cong: 15 quạt ≥ 5 bậc, không cái nào trúng.

KHUNG-01 thêm hai luật cho bộ hồ sơ: vế chỉ có 3-5 bậc nét liền vẫn là thang khi sau nét cắt còn hàng bậc nét đứt; và
mặt bằng đã có thang vẽ trọn thì bỏ các mảng nét song song khác (gạch lát, lam).
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Final

import numpy as np
from numpy.typing import NDArray

from packages.domain.drawing_set.cores.detect import MIN_TREADS
from packages.domain.drawing_set.cores.evidence import is_wordy
from packages.vision.stairs.filters import filter_stairs, merge_flights
from packages.vision.stairs.primitives import merge_pairs
from packages.vision.stairs.straight import SAME_GOING, find_stairs
from packages.vision.stairs.types import StairCheck, Stairwell, TextBox

DASHED_MORE: Final = 3
"""Số bậc nét đứt tối thiểu sau nét cắt để coi là thang thật."""
WELL_GAP_MM: Final = 1200.0
"""Giếng thang rộng nhất giữa hai vế (anh28: 870 mm); `straight.MERGE_MM` chỉ gộp tới 700 mm."""
_LOOK_AHEAD: Final = 6
"""Số bậc kế tiếp được nhìn sau mỗi đầu ô: một, hai bậc đầu còn vướng đường gãy."""
_ROW_SLACK_PX: Final = 3
"""Lệch dồn của bước đo sau `_LOOK_AHEAD` bậc."""
_DASH_COVER: Final = (0.35, 0.88)
"""Phần mực của một hàng nét đứt (bộ hồ sơ mẫu: vạch 9 px, khe 5 px)."""
_DASH_RUNS: Final = 4
_INK: Final = 200
"""Mức xám dưới đó là mực: nét đứt mảnh 1 px render ra xám 106-145."""
_WHOLE_TREADS: Final = 10
"""Thang vẽ trọn (tầng trên cùng) có ít nhất chừng này bậc; ô gạch nhầm có đủ hai vế và nét dọc chỉ 6-8 nét."""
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


def _is_dashed(rows: NDArray[np.bool_]) -> bool:
    """Một trong các hàng px `rows` là nét đứt: mực phủ trong `_DASH_COVER`, ngắt thành ≥ `_DASH_RUNS` vạch.

    Lấy hàng nhiều mực nhất: đường gạch lát là nét liền (phủ ~1) nên trượt, gạch chéo vật liệu phủ quá thưa.
    """
    row = rows[int(np.argmax(rows.mean(axis=1)))]
    runs = int(np.count_nonzero(np.diff(row.astype(np.int8)) == 1)) + int(row[0])
    return _DASH_COVER[0] <= float(row.mean()) <= _DASH_COVER[1] and runs >= _DASH_RUNS


def _goes_on_dashed(gray: NDArray[np.uint8], mm_per_px: float, well: Stairwell) -> bool:
    """Sau một đầu ô có ≥ `DASHED_MORE` bậc nét đứt đúng bước: phần thang phía trên nét cắt, chỉ thang thật mới có.

    shortcut: chỉ ô có bậc ngang hoặc dọc trang; thêm hướng khi có hồ sơ vẽ thang xiên bằng nét đứt.
    """
    if well.angle_deg not in {0.0, 90.0}:
        return False
    x0, y0, x1, y1 = well.box
    ink = gray < _INK
    if well.angle_deg == 90.0:  # bậc dọc: lật trang để bậc luôn là hàng
        ink, x0, y0, x1, y1 = ink.T, y0, x0, y1, x1
    left, right, pitch = int(x0) + 2, int(x1) - 1, well.pitch_mm / mm_per_px
    for edge, side in ((y0, -1), (y1, 1)):
        found = 0
        for step in range(1, _LOOK_AHEAD + 1):
            at = round(edge + side * step * pitch)
            rows = ink[max(0, at - _ROW_SLACK_PX) : at + _ROW_SLACK_PX + 1, left:right]
            found += bool(rows.size) and _is_dashed(rows)
        if found >= DASHED_MORE:
            return True
    return False


def _around_one_well(a: Stairwell, b: Stairwell, mm_per_px: float) -> bool:
    """Hai vế của một thang quanh giếng rộng: cùng hướng, cùng bước, đầu cuối lệch ≤ 2 bậc, cách ≤ `WELL_GAP_MM`."""
    pitch = min(a.pitch_mm, b.pitch_mm)
    if (
        a.angle_deg != b.angle_deg
        or a.angle_deg not in {0.0, 90.0}
        or abs(a.pitch_mm - b.pitch_mm) > SAME_GOING * pitch
    ):
        return False
    run = 1 if a.angle_deg == 0.0 else 0  # bậc ngang trang thì đường đi theo y
    level = max(abs(a.box[run] - b.box[run]), abs(a.box[run + 2] - b.box[run + 2]))
    gap = max(a.box[1 - run], b.box[1 - run]) - min(a.box[3 - run], b.box[3 - run])
    return level * mm_per_px <= 2 * pitch and 0 <= gap * mm_per_px <= WELL_GAP_MM


def _one_stair(a: Stairwell, b: Stairwell) -> Stairwell:
    """Một ô ôm cả hai vế."""
    box = (min(a.box[0], b.box[0]), min(a.box[1], b.box[1]), max(a.box[2], b.box[2]), max(a.box[3], b.box[3]))
    return replace(a, box=box, n_treads=a.n_treads + b.n_treads, n_flights=a.n_flights + b.n_flights, kind="stair")


def _is_whole(check: StairCheck) -> bool:
    """Ô có số bậc liên tiếp, hoặc là thang vẽ trọn: ≥ `_WHOLE_TREADS` bậc, hai vế, mũi tên dọc đường đi."""
    whole = check.well.n_treads >= _WHOLE_TREADS and {"two flights", "arrow along run"} <= set(check.evidence)
    return whole or "step numbers" in check.evidence


def _alike(a: Stairwell, b: Stairwell) -> bool:
    """Hai ô cùng bước và cùng bề rộng bậc: hai vế, hai thang của một nhà vẽ giống nhau, mảng gạch thì không."""
    going, tread = ((min(p, q), max(p, q)) for p, q in ((a.pitch_mm, b.pitch_mm), (_tread(a), _tread(b))))
    return going[1] - going[0] <= SAME_GOING * going[0] and tread[1] - tread[0] <= SAME_GOING * tread[0]


def _tread(well: Stairwell) -> float:
    """Chiều dài một nét bậc (px): cạnh hộp nằm dọc nét."""
    x0, y0, x1, y1 = well.box
    return y1 - y0 if well.angle_deg == 90.0 else x1 - x0


def plan_stairs(gray: NDArray[np.uint8], mm_per_px: float, texts: Sequence[TextBox] = ()) -> list[StairCheck]:
    """Ô thang giữ lại trên một mặt bằng (hộp px, điểm `stair_score`), theo luật R1 ở đầu tệp.

    Dò trên ảnh đã xoá chữ, lọc trên ảnh gốc kèm chữ (phép `table` cần chữ). Hộp trả về chỉ ôm bậc nét liền: tầng dưới
    vẽ vế đi tới nét cắt, và web đọc chân thang từ chỗ ấy. Bậc nét đứt nối tiếp (`_goes_on_dashed`) chứng minh ô là
    thang thật nên ô ít bậc cũng được nhận. Đã có ô chắc chắn (nét đứt nối tiếp, hay `_is_whole`) thì ô không bằng chứng
    là dò nhầm, trừ khi vẽ giống ô chắc chắn (`_alike`: thang thứ hai không ghi số bậc). `mm_per_px` sai → `ValueError`
    từ `find_stairs`; không có thang → `[]`.
    """
    wells = merge_flights(find_stairs(erase_texts(gray, texts, mm_per_px), mm_per_px), mm_per_px)
    wells = merge_pairs(wells, lambda a, b: _around_one_well(a, b, mm_per_px), _one_stair)
    kept: list[tuple[StairCheck, bool]] = []
    for check in filter_stairs(gray, mm_per_px, wells, texts):
        dashed = check.keep and _goes_on_dashed(gray, mm_per_px, check.well)
        if check.keep and (dashed or check.well.n_treads >= MIN_TREADS):
            kept.append((check, dashed or _is_whole(check)))
    sures = [check.well for check, sure in kept if sure]
    return [check for check, _ in kept if not sures or any(_alike(check.well, well) for well in sures)]
