"""Chuỗi dò thang thẳng cho một mặt bằng của đường sản phẩm (NHA-56, đóng NO-869).

Đúng chuỗi đã đo trên 223 mặt bằng truth_v3 (`F:/runs/nha-56-stairs/RESULT.md`, luật R1): xoá chữ có nghĩa →
`find_stairs` → `merge_flights` → giữ ≥ `MIN_TREADS` bậc → `filter_stairs` trên ảnh gốc, giữ `keep`. Dev P 0,64 /
R 0,66, test P 0,80 / R 0,67. Không dùng lớp YOLO `stair`: model sản phẩm (yolo11m-v4-ft-B) cho 0 hộp thang trên
cả 223 mặt bằng nên không xác nhận hay phủ quyết được gì. Không dùng quạt cong: 15 quạt ≥ 5 bậc, không cái nào trúng.

KHUNG-01 thêm hai luật cho bộ hồ sơ: vế chỉ có 3-5 bậc nét liền vẫn là thang khi sau nét cắt còn hàng bậc nét đứt; và
mặt bằng đã có thang vẽ trọn thì bỏ các mảng nét song song khác (gạch lát, lam).

KHUNG-02: hộp thang hai vế ôm cả bậc còn sót và chiếu nghỉ (`_with_landing`). Hộp chỉ ôm bậc thì gần vuông, web lấy
cạnh dài làm hướng đi nên dựng thang xoay 90°.
"""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

import cv2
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
_DASH_GAP_PX: Final = 9
"""Cửa sổ nối vạch của nét đứt (khe 5 px)."""
_DEEP_LANDING_MM: Final = 2200.0
"""Từ bậc cuối tới tường đối diện, kể cả chỗ thừa sau chiếu nghỉ (can03: 1,88 m); chỉ cho thang nét đứt, hay thang có
đường vòng."""
_BESIDE: Final = 0.7
"""Phần bậc nét đứt của vế đi mà vế bên cũng phải có."""
_INK: Final = 200
"""Mức xám dưới đó là mực: nét đứt mảnh 1 px render ra xám 106-145."""
_WHOLE_TREADS: Final = 10
"""Thang vẽ trọn (tầng trên cùng) có ít nhất chừng này bậc; ô gạch nhầm có đủ hai vế và nét dọc chỉ 6-8 nét."""
_FULL_COVER: Final = 0.8
"""Phần mực của một hàng coi là nét liền suốt bề ngang; số bậc, mũi tên không làm hụt tới mức này."""
_TURN_RIM: Final = 0.5
"""Đường đi vòng ở chiếu nghỉ chỉ nối giữa hai vế, nên mực ở hai mép ngoài ít hơn chừng này."""
_TILED_LANDING_MM: Final = 1200.0
"""Bề sâu thường gặp của chiếu nghỉ, để chọn mép giữa các đường gạch lát."""
_SKIP_TREADS: Final = 2.25
"""Khe lớn nhất (theo bước) giữa hai bậc kề nhau: một bậc có thể bị mũi tên, số bậc che."""
_WALL_PX: Final = 2
"""Nét tường đậm hơn chừng này (px); tay vịn quanh giếng là nét mảnh."""
_TWO_FLIGHTS_MM: Final = 1400.0
"""Bề ngang nhỏ nhất của thang hai vế."""
_LANDING_MM: Final = (650.0, 1700.0)
"""Bề sâu chiếu nghỉ đo từ bậc cuối tới mép ngoài."""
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


@dataclass(frozen=True, slots=True)
class _Rows:
    """Nét liền chạy ngang ô: vị trí từng hàng, và hàng nào chạy suốt qua giếng (gạch lát, mép chiếu nghỉ, tường)."""

    at: list[int]
    through: list[bool]


def _rows(ink: NDArray[np.bool_]) -> _Rows:
    """Nét phủ kín cả hai vế, từ trên xuống. Bậc thang đứt ở giếng giữa hai vế, đường gạch lát thì chạy suốt."""
    width = ink.shape[1]
    sides = np.minimum(ink[:, : int(0.35 * width)].mean(axis=1), ink[:, int(0.65 * width) :].mean(axis=1))
    full = np.concatenate(([False], sides >= _FULL_COVER, [False]))
    spans = list(zip(np.flatnonzero(full[1:] & ~full[:-1]), np.flatnonzero(~full[1:] & full[:-1]), strict=True))
    middle = ink[:, int(0.46 * width) : int(0.54 * width)]
    return _Rows([int(a + b) // 2 for a, b in spans], [bool(middle[a:b].any(axis=0).all()) for a, b in spans])


def _turns(rows: NDArray[np.bool_]) -> bool:
    """Trong dải chiếu nghỉ có nét ngang nối giữa hai vế: đường đi vòng, hở cả hai mép (đường gạch thì chạm mép)."""
    tenth = max(1, rows.shape[1] // 10)
    across = rows[:, int(0.35 * rows.shape[1]) : int(0.65 * rows.shape[1])].mean(axis=1) >= _FULL_COVER
    rims = np.maximum(rows[:, :tenth].mean(axis=1), rows[:, -tenth:].mean(axis=1))
    return bool(np.any(across & (rims < _TURN_RIM)))


def _reach(ink: NDArray[np.bool_], pitch: float, mm_per_px: float) -> tuple[int, int | None, bool]:
    """Từ giữa ô (hàng 0) đi ra: (bậc xa nhất còn đúng bước, mép ngoài chiếu nghỉ nếu có, có đường vòng không).

    Bậc của thang hai vế đứt ở giếng, nên nét chạy suốt không phải bậc, trừ đúng một bậc ngoài cùng (nét ấy khép miệng
    giếng). Mép chiếu nghỉ là nét đầu tiên sau bậc cuối; nét ấy gần quá (gạch lát chiếu nghỉ) thì lấy nét có bề sâu gần
    một vế nhất.
    """
    rows, last = _rows(ink), 0
    for at, through in zip(rows.at, rows.through, strict=True):
        if at - last > _SKIP_TREADS * pitch:
            break
        last = last if through else at
    cap = [at for at in rows.at if 0.75 * pitch <= at - last <= 1.25 * pitch]
    third = ink.shape[1] // 3
    well = ink[
        last + 3 : last + round(pitch) - 2, third:-third
    ]  # tay vịn giếng còn chạy hết bậc cuối, nét mép thì không vẽ
    last = cap[0] if cap else last + round(pitch) if well.size and well.mean(axis=0).max() >= _FULL_COVER else last
    low, high = (v / mm_per_px for v in _LANDING_MM)
    past = [at for at in rows.at if at - last > 0.5 * pitch]
    edges = [at for at in past if low <= at - last <= high]
    if not edges:  # chiếu nghỉ sâu hơn thường lệ (tum can03: 1,87 m) phải thấy đường vòng mới tin
        beyond = next((at for at in past if high < at - last <= _DEEP_LANDING_MM / mm_per_px), None)
        turns = beyond is not None and _turns(ink[last + 3 : beyond - 2])
        return last, beyond if turns else None, turns
    deep = min(ink.shape[1] / 2, _TILED_LANDING_MM / mm_per_px)
    edge = edges[0] if past[0] == edges[0] else min(edges, key=lambda at: abs(at - last - deep))
    return last, edge, _turns(ink[last + 3 : edge - 2])


def _between_walls(band: NDArray[np.bool_]) -> list[tuple[int, int]]:
    """Các khoảng cột giữa những nét tường đậm chạy suốt đường đi: vế bên kia tường là gạch lát phòng cạnh."""
    solid = np.concatenate(([True], band.mean(axis=0) >= _FULL_COVER, [True]))
    ends = np.flatnonzero(solid)
    thick = [k for k in ends if k in (0, len(solid) - 1) or solid[max(0, k - _WALL_PX) : k + 1].all()]
    return [(int(a), int(b) - 1) for a, b in itertools.pairwise(thick) if b - a > 1]


def _with_landing(gray: NDArray[np.uint8], mm_per_px: float, well: Stairwell) -> Stairwell:
    """Ô hai vế khoanh lại cho trọn: đủ bậc ở hai đầu và chiếu nghỉ, để cạnh dài của hộp là hướng đi của thang.

    Ô ba vế bị gộp nhầm gạch lát phòng bên thì chỉ giữ khoảng giữa hai tường có thang hai vế.
    shortcut: chỉ thang hai vế có giếng, bậc ngang hoặc dọc trang; thêm khi có hồ sơ vẽ thang xiên hay hai vế dính nhau.
    """
    if well.n_flights < 2 or well.angle_deg not in {0.0, 90.0}:
        return well
    x0, y0, x1, y1 = (round(v) for v in well.box)
    ink = gray < _INK
    if well.angle_deg == 90.0:  # bậc dọc: lật trang để bậc luôn là hàng
        ink, x0, y0, x1, y1 = ink.T, y0, x0, y1, x1
    spans = [(x0, x1)]
    if well.n_flights > 2:
        found = [
            (x0 + a, x0 + b) for a, b in _between_walls(ink[y0:y1, x0:x1]) if (b - a) * mm_per_px >= _TWO_FLIGHTS_MM
        ]
        spans = found or spans
    for left, right in spans:
        run = _run(ink[:, left:right], y0, y1, well.pitch_mm, mm_per_px)
        if run is not None:
            box = (left, run[0], right, run[1]) if well.angle_deg == 0.0 else (run[0], left, run[1], right)
            return replace(well, box=(float(box[0]), float(box[1]), float(box[2]), float(box[3])))
    return well


def _climbs_on(band: NDArray[np.bool_]) -> bool:
    """Trong dải còn ít nhất hai bậc chỉ có ở một vế: vế kia vẽ tới nét cắt nên `_rows` không đếm các bậc này."""
    width = band.shape[1]
    left, right = (
        part.mean(axis=1) >= _FULL_COVER for part in (band[:, : int(0.35 * width)], band[:, int(0.65 * width) :])
    )
    lone = np.concatenate(([False], left ^ right))
    return int(np.count_nonzero(lone[1:] & ~lone[:-1])) >= 2


def _run(ink: NDArray[np.bool_], y0: int, y1: int, pitch_mm: float, mm_per_px: float) -> tuple[int, int] | None:
    """Đầu và cuối đường đi của thang hai vế đứng giữa hàng `y0` và `y1`, kể cả chiếu nghỉ; không có giếng → `None`.

    Chiếu nghỉ là dải trống tới mép kế tiếp, ở đầu có đường đi vòng; không thấy đường vòng thì phải chỉ một đầu có dải.
    Vế kia còn bậc ở ngoài chỗ dừng thì giữ đầu cũ của ô.
    """
    margin, far = max(2, round(0.03 * ink.shape[1])), round((_DEEP_LANDING_MM + 2 * pitch_mm) / mm_per_px)
    band, middle = ink[:, margin : ink.shape[1] - margin], (y0 + y1) // 2
    inside = _rows(band[max(0, y0) : y1 + 1]).through
    if sum(inside) > len(inside) / 2 or not inside:
        return None
    up, down = band[max(0, y0 - far) : middle + 1][::-1], band[middle : y1 + far]
    ends = [_reach(side, pitch_mm / mm_per_px, mm_per_px) for side in (up, down)]
    seen = [k for k, (_, edge, _) in enumerate(ends) if edge is not None]
    turned = [k for k in seen if ends[k][2]] or seen
    reach = [ends[0][0], ends[1][0]]
    if len(turned) == 1:
        reach[turned[0]] = ends[turned[0]][1] or reach[turned[0]]
    top, bottom = middle - reach[0], middle + reach[1]
    if top > y0 and _climbs_on(band[max(0, y0) : max(0, top - 2)]):
        top = y0
    if bottom < y1 and _climbs_on(band[bottom + 3 : y1 + 1]):
        bottom = y1
    return top, bottom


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


def _dashed_rows(band: NDArray[np.bool_], start: int, step: float) -> list[int]:
    """Các hàng nét đứt đúng bước `step` (dấu là chiều đi) liền nhau, kể từ hàng `start`; được sót một bậc."""
    found: list[int] = []
    at, missed = float(start), 0
    while missed < 2 and 0 <= at + step < band.shape[0]:
        at += step
        top = max(0, round(at) - _ROW_SLACK_PX)
        rows = band[top : round(at) + _ROW_SLACK_PX + 1]
        missed = 0 if _is_dashed(rows) else missed + 1
        if not missed:
            at = float(top + int(np.argmax(rows.mean(axis=1))))
            found.append(round(at))
    return found


def _outer_edge(ink: NDArray[np.bool_], rows: Sequence[int], inner: int, limit: int) -> int:
    """Cột ngoài cùng của vế bên: từ cột `inner` đi về `limit` tới khi hết nét bậc hoặc gặp nét tường, tay vịn."""
    step = 1 if limit > inner else -1
    cols = np.arange(inner, limit, step)
    treads = np.mean([ink[max(0, at - 1) : at + 2, cols].any(axis=0) for at in rows], axis=0) >= 0.5
    ends = sorted(rows)
    walls = np.mean([ink[(low + high) // 2, cols] for low, high in itertools.pairwise(ends)], axis=0) >= _FULL_COVER
    stop = np.flatnonzero(~treads | walls)
    return int(cols[stop[0]]) if stop.size else limit


def _beside(ink: NDArray[np.bool_], rows: Sequence[int], span: tuple[int, int], gap: int) -> tuple[int, int]:
    """Hai mép của thang sau khi thêm vế bên: cùng bề rộng, cách ≤ `gap` px, có nét đứt ở cùng các hàng `rows`."""
    left, right = span
    width, tries = right - left, []
    for shift in range(width, width + gap, 2):
        for start in (left - shift, left + shift):
            if start >= 0 and start + width <= ink.shape[1]:
                band = ink[:, start + 2 : start + width - 1]
                hits = sum(_is_dashed(band[max(0, at - _ROW_SLACK_PX) : at + _ROW_SLACK_PX + 1]) for at in rows)
                tries.append((hits, start + width // 2))
    hits, middle = max(tries, key=lambda item: item[0], default=(0, left))
    if hits < _BESIDE * len(rows):
        return span
    limit = max(0, left - width - gap) if middle < left else min(ink.shape[1], right + width + gap)
    # Nối vạch của nét đứt theo hàng để mép vế đo được cả ở chỗ khe.
    joined = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, _DASH_GAP_PX), np.uint8)) > 0
    edge = _outer_edge(joined, rows, middle, limit)
    return min(left, edge), max(right, edge)


def _whole_well(gray: NDArray[np.uint8], mm_per_px: float, well: Stairwell) -> Stairwell:
    """Ô thang khoanh cả phần nét đứt: vế đi sau nét cắt, vế về bên cạnh, chiếu nghỉ; không có nét đứt → ô cũ.

    Tầng trên cùng không còn tầng nào vẽ trọn thang ấy (can03: cả ba tầng chỉ vẽ vế đi tới nét cắt).
    """
    if well.angle_deg not in {0.0, 90.0}:
        return well
    x0, y0, x1, y1 = (round(v) for v in well.box)
    ink = gray < _INK
    if well.angle_deg == 90.0:  # bậc dọc: lật trang để bậc luôn là hàng
        ink, x0, y0, x1, y1 = ink.T, y0, x0, y1, x1
    pitch, own = well.pitch_mm / mm_per_px, ink[:, x0 + 2 : x1 - 1]
    up, down = _dashed_rows(own, y0, -pitch), _dashed_rows(own, y1, pitch)
    rows = up if len(up) >= len(down) else down
    if len(rows) < DASHED_MORE:
        return well
    left, right = _beside(ink, rows, (x0, x1), round(WELL_GAP_MM / mm_per_px))
    far = rows[-1]
    if (left, right) != (x0, x1):  # chiếu nghỉ: từ bậc nét đứt cuối tới nét ngang kế tiếp suốt bề ngang
        low, high = (round(v / mm_per_px) for v in (_LANDING_MM[0], _DEEP_LANDING_MM))
        past = ink[far + low : far + high] if rows is down else ink[max(0, far - high) : max(0, far - low)][::-1]
        full = np.flatnonzero(past[:, left:right].mean(axis=1) >= _FULL_COVER)
        if full.size:
            far += (low + int(full[0])) * (1 if rows is down else -1)
    top, bottom = min(y0, far), max(y1, far)
    box = (left, top, right, bottom) if well.angle_deg == 0.0 else (top, left, bottom, right)
    flights = 1 if (left, right) == (x0, x1) else 2
    return replace(well, box=(float(box[0]), float(box[1]), float(box[2]), float(box[3])), n_flights=flights)


def plan_stairs(
    gray: NDArray[np.uint8], mm_per_px: float, texts: Sequence[TextBox] = (), *, top_storey: bool = False
) -> list[StairCheck]:
    """Ô thang giữ lại trên một mặt bằng (hộp px, điểm `stair_score`), theo luật R1 ở đầu tệp.

    Dò trên ảnh đã xoá chữ, lọc trên ảnh gốc kèm chữ (phép `table` cần chữ). Hộp trả về chỉ ôm bậc nét liền: tầng dưới
    vẽ vế đi tới nét cắt, và web đọc chân thang từ chỗ ấy. Bậc nét đứt nối tiếp (`_goes_on_dashed`) chứng minh ô là
    thang thật nên ô ít bậc cũng được nhận. Đã có ô chắc chắn (nét đứt nối tiếp, hay `_is_whole`) thì ô không bằng chứng
    là dò nhầm, trừ khi vẽ giống ô chắc chắn (`_alike`: thang thứ hai không ghi số bậc). `mm_per_px` sai → `ValueError`
    từ `find_stairs`; không có thang → `[]`. `top_storey`: hộp ôm luôn phần thang nét đứt (`_whole_well`).
    """
    wells = merge_flights(find_stairs(erase_texts(gray, texts, mm_per_px), mm_per_px), mm_per_px)
    wells = merge_pairs(wells, lambda a, b: _around_one_well(a, b, mm_per_px), _one_stair)
    kept: list[tuple[StairCheck, bool]] = []
    for check in filter_stairs(gray, mm_per_px, wells, texts):
        # Thang vẽ tới nét cắt chỉ có một, hai vế; nhiều "vế" là sàn gỗ, nét đứt quanh nó là mái hiên (can08).
        dashed = check.keep and check.well.n_flights <= 2 and _goes_on_dashed(gray, mm_per_px, check.well)
        if check.keep and (dashed or check.well.n_treads >= MIN_TREADS):
            kept.append((check, dashed or _is_whole(check)))
    sures = [check.well for check, sure in kept if sure]
    found = [check for check, _ in kept if not sures or any(_alike(check.well, well) for well in sures)]
    trimmed = [replace(check, well=_with_landing(gray, mm_per_px, check.well)) for check in found]
    if not top_storey:
        return trimmed
    return [
        replace(check, well=_whole_well(gray, mm_per_px, check.well)) if check.well.n_flights == 1 else check
        for check in trimmed
    ]
