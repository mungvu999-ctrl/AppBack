"""Một tờ mặt bằng mái → các khối mái theo mm, và lưới trục để đặt chúng lên mặt bằng tầng (MAI-01).

- `roof_sheet(image, crop, texts)` → JSON lưu ở `machine.roofLines.sheet`: tỉ lệ, điểm tự kiểm, khối mái, trục.
- `grid_lines(image, crop)` → toạ độ các trục định vị của một hình mặt bằng.

Tờ mái và mặt bằng tầng vẽ cùng một lưới trục nhưng đặt ở chỗ khác nhau trên giấy, có khi khác tỉ lệ. Trục là nét chấm
gạch chạy gần hết khung hình nên dò được bằng hình thái đơn giản; khớp hai dãy
(`packages.domain.drawing_set.roof_sheet`) khoảng cách trục cho độ dời đúng tới ~5 mm (đo 11 căn), trong khi khớp theo
tâm đường bao tường sai tới nửa mét khi mái phụ chỉ thò ra một phía.

Toạ độ mm tính từ góc trên trái **trang**. Ảnh trang cỡ khác A3 200 dpi được co về cỡ đó vì ngưỡng px của `faces`,
`planes` đo ở đó.
"""

import math
import re
from collections.abc import Sequence
from itertools import combinations
from typing import Any, Final

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.domain.scale import classify_scale_range
from packages.vision.dimensions import parse_length_mm
from packages.vision.roofs.blocks import Block, roof_blocks
from packages.vision.roofs.faces import TooDenseError, roof_faces
from packages.vision.roofs.marks import NO_MARKS, HouseMarks
from packages.vision.roofs.planes import RoofText

__all__ = ["decode_page", "grid_lines", "roof_sheet"]

type Crop = tuple[float, float, float, float]
type RawText = tuple[str, tuple[float, float, float, float], float]

_BASE_SIDE: Final = 3308
_SAME_SIZE: Final = 0.02
_MIN_CHAIN: Final = 3
_CENTRED: Final = 6.0
"""px: chữ kích thước ghi giữa đoạn của nó."""
_SPREAD: Final = 0.007
"""Hai tỉ số lệch dưới mức này là một (tim trục sai 1 px trên bước trục 3 m là 0,4 %)."""
_LEVEL: Final = re.compile(r"\s*[+±-]")
_INK: Final = 225
_DASH: Final = 13
"""Khe lớn nhất (px) giữa hai gạch của nét trục chấm gạch."""
_AXIS_RUN: Final = 0.45
"""Trục chạy ít nhất 45 % cạnh khung hình; nét mái, tường ngắn hơn."""
_AXIS_INK: Final = 0.93
"""Phần có mực dọc trục; nét liền (khung tên, đường dóng) gần 1."""
_FIT_DIGITS: Final = 3


def decode_page(png: bytes) -> tuple[NDArray[np.uint8], tuple[int, int]]:
    """Ảnh trang RGB co về cạnh dài A3 200 dpi, và khổ (rộng, cao) px gốc; không giải mã được → `ValueError`."""
    decoded = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if decoded is None:
        raise ValueError("ảnh trang không giải mã được")
    size = (decoded.shape[1], decoded.shape[0])
    factor = _BASE_SIDE / max(size)
    if abs(factor - 1) > _SAME_SIZE:
        way = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
        decoded = cv2.resize(decoded, None, fx=factor, fy=factor, interpolation=way)
    return np.asarray(cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB), dtype=np.uint8), size


def _cut(image: NDArray[np.uint8], crop: Crop) -> tuple[NDArray[np.uint8], tuple[int, int]]:
    """Phần ảnh trong khung hình và gốc px của nó trên trang."""
    height, width = image.shape[:2]
    x0, y0 = max(0, int(crop[0] * width)), max(0, int(crop[1] * height))
    part = image[y0 : y0 + int(crop[3] * height), x0 : x0 + int(crop[2] * width)]
    if min(part.shape[:2]) < _DASH:
        raise ValueError("khung hình suy biến")
    return part, (x0, y0)


def _mm_per_px(texts: Sequence[RoofText], axes: tuple[Sequence[float], Sequence[float]]) -> float | None:
    """Tỉ lệ từ số ghi giữa hai trục: chữ có tâm nằm giữa đúng hai trục thì số của nó là khoảng cách hai trục ấy. Tỉ số
    được nhiều **chữ** cùng ý nhất (một chữ khớp nhiều cặp trục đối xứng quanh nó, chỉ một cặp đúng), rồi tổng số mm
    chia tổng số px: sai số dưới 1 px của tim trục loãng theo tổng. Dưới `_MIN_CHAIN` chữ → `None`: không đoán.

    Không dùng `dimension_spans` (đo vạch giới hạn): trên tờ mái đo được, chuỗi của nó sót quá nửa và lệch 1-3 % vì trục
    và mép mái cắt qua đường kích thước.
    """
    spans: list[tuple[int, float, float]] = []  # (chữ, mm, px)
    for index, text in enumerate(texts):
        value = parse_length_mm(text.text)
        x0, y0, x1, y1 = text.box
        if value is None or _LEVEL.match(text.text):
            continue
        way = int(y1 - y0 > x1 - x0)
        centre = ((x0 + x1) / 2, (y0 + y1) / 2)[way]
        spans += [
            (index, float(value), high - low)
            for low, high in combinations(sorted(axes[way]), 2)
            if abs((low + high) / 2 - centre) <= _CENTRED and classify_scale_range(value / (high - low)) == "inRange"
        ]

    def agreeing(ratio: float) -> list[tuple[int, float, float]]:
        """Các cặp cùng tỉ số `ratio`."""
        return [span for span in spans if abs(span[1] / span[2] - ratio) <= _SPREAD * ratio]

    best = max(
        (agreeing(mm / px) for _, mm, px in spans), key=lambda group: len({span[0] for span in group}), default=[]
    )
    if len({index for index, _, _ in best}) < _MIN_CHAIN:
        return None
    return sum(mm for _, mm, _ in best) / sum(px for _, _, px in best)


def _axis_columns(ink: NDArray[np.uint8]) -> list[float]:
    """Vị trí x của các nét chấm gạch đứng dài trên ảnh mực 0/1."""
    height, width = ink.shape
    near = cv2.dilate(ink, np.ones((1, 3), np.uint8))
    closed = cv2.morphologyEx(near, cv2.MORPH_CLOSE, np.ones((_DASH, 1), np.uint8))
    run, best, end = (np.zeros(width, dtype=np.int64) for _ in range(3))
    for row in range(height):
        run = (run + 1) * closed[row]
        longer = run > best
        best[longer], end[longer] = run[longer], row
    found: list[list[tuple[int, int]]] = []
    for x in np.flatnonzero(best > _AXIS_RUN * height).tolist():
        length, stop = int(best[x]), int(end[x])
        if near[stop - length + 1 : stop + 1, x].mean() > _AXIS_INK:
            continue
        if found and x - found[-1][-1][0] <= 3:
            found[-1].append((x, length))
        else:
            found.append([(x, length)])
    return [float(np.average([x for x, _ in line], weights=[size for _, size in line])) for line in found]


def grid_lines(image: NDArray[np.uint8], crop: Crop) -> dict[str, list[float]]:
    """Trục định vị của hình `crop` trên trang `image` (từ `decode_page`), dạng **tỉ lệ trang**: `x` là các trục đứng,
    `y` các trục ngang."""
    part, (x0, y0) = _cut(image, crop)
    ink = (part.min(axis=2) < _INK).astype(np.uint8)
    height, width = image.shape[:2]
    return {
        "x": [round((x + x0) / width, 7) for x in _axis_columns(ink)],
        "y": [round((y + y0) / height, 7) for y in _axis_columns(np.ascontiguousarray(ink.T))],
    }


def _block_json(block: Block, origin: tuple[float, float]) -> dict[str, Any]:
    """Một khối theo mm trang: khung, các mặt `[dx, dy, độ, cốt mép]`, mặt bằng cắt đỉnh, cốt có thật hay không,
    và điều chưa đối chiếu được."""
    x, y = origin
    return {
        "box": [round(v, 1) for v in (block.x0 + x, block.y0 + y, block.x1 + x, block.y1 + y)],
        "sides": [
            [*down, round(math.degrees(math.atan(side.tan)), 2), round(side.eave, 1)]
            for down, side in block.sides.items()
        ],
        "cap": None if block.cap is None else round(block.cap, 1),
        "level": block.level,
        "doubts": sorted(block.doubts),
    }


def roof_sheet(
    image: NDArray[np.uint8], crop: Crop, texts: Sequence[RawText], marks: HouseMarks = NO_MARKS
) -> dict[str, Any]:
    """Khối mái của hình mái `crop` trên trang `image` (từ `decode_page`); `texts` là chữ, hộp theo **tỉ lệ
    trang** và độ tin OCR; `marks` là cốt và độ dốc ghi ở mặt đứng, mặt cắt của bộ.

    `{"status": "ok", "mmPerPx", "fit", "axes", "blocks"}`; không suy được tỉ lệ → `{"status": "noScale"}`; không có mặt
    dốc nào (mái bằng, tờ không đọc nổi) → `{"status": "noSlopes"}`; dày nét hơn mọi tờ mái thật (trang nhiễu) →
    `{"status": "tooDense", "counts"}` (số nét, đầu nét xiên, ô lúc dừng). Ba trường hợp sau tầng gọi dùng đường mái cũ.
    """
    part, (x0, y0) = _cut(image, crop)
    height, width = image.shape[:2]
    inside = [
        RoofText(text, (a * width - x0, b * height - y0, c * width - x0, d * height - y0), confidence)
        for text, (a, b, c, d), confidence in texts
        if crop[0] <= (a + c) / 2 <= crop[0] + crop[2] and crop[1] <= (b + d) / 2 <= crop[1] + crop[3]
    ]
    axes = grid_lines(image, crop)
    xs, ys = [x * width for x in axes["x"]], [y * height for y in axes["y"]]
    mm = _mm_per_px(inside, ([x - x0 for x in xs], [y - y0 for y in ys]))
    if mm is None:
        return {"status": "noScale"}
    try:
        faces = roof_faces(part, [text.box for text in inside])
    except TooDenseError as exc:
        return {"status": "tooDense", "counts": exc.counts}
    blocks, fit = roof_blocks(faces, inside, mm, marks)
    if not blocks:
        return {"status": "noSlopes"}
    return {
        "status": "ok",
        "mmPerPx": round(mm, 5),
        "fit": round(fit, _FIT_DIGITS),
        "axes": {"x": [round(x * mm, 1) for x in xs], "y": [round(y * mm, 1) for y in ys]},
        "blocks": [_block_json(block, (x0 * mm, y0 * mm)) for block in blocks],
    }
