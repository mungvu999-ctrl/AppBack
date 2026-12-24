"""Đọc lại nhãn độ dốc và cốt cao độ trên tờ mái (MAI-01).

Nhãn `i = 30°` cao ~2 mm nằm sát cuống mũi tên, nửa số xoay dọc; cốt "+6.900" hay bị nét hip hay tường khuất cắt ngang.
Bộ **dò** chữ bỏ sót hơn nửa nhãn dốc và một phần cốt, nhưng bộ **nhận dạng** đọc đúng gần hết khi được đưa đúng ô (đo 4
tờ, 20/20 nhãn). Mũi tên và tam giác dấu cốt thì dò được chắc từ nét, nên ô chữ được suy từ chúng: nhãn dốc phía trên
cuống ngang, bên phải cuống dọc (chữ đọc từ dưới lên); cốt ở bên phải tam giác — đúng quy ước ghi chữ kỹ thuật.
"""

import re
from collections.abc import Callable, Iterator, Sequence
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.domain.drawing_set.titles import fold
from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.vision.roofs.faces import Vec, arrows, solids

__all__ = ["LineReader", "roof_labels", "with_roof_labels"]

type LineReader = Callable[[NDArray[np.uint8]], tuple[str, float]]
"""Bộ nhận dạng một dòng chữ: ảnh RGB dòng nằm ngang → `(chữ, tin cậy)`."""
type Patch = tuple[int, int, int, int]

_SLOPE: Final = re.compile(r"=\s*(\d{1,2}(?:[.,]\d)?)\s*([°º℃*%]?)")
_LEVEL: Final = re.compile(r"([+-])\s?(\d{1,2})[.,:](\d{3})(?!\d)")
_MIN_CONFIDENCE: Final = 0.5
_BACK: Final = 28
_HALF: Final = 42
_NEAR: Final = 4
_FAR: Final = 30
_LEVEL_BOX: Final = (4, -12, 74, 14)
"""Ô chữ cốt so với tâm tam giác (đo 11 tờ: chữ từ +3..+10 tới +53..+61 px ngang, -9..+12 px dọc)."""
_CAPTION_STEP: Final = 21
_CAPTION_MORE: Final = 6
"""Chữ kèm ("mép mái", "đỉnh mái") ở dòng ngay dưới số, dài hơn số một chút."""
_ROOF: Final = "MA"
"""Chỉ nhận chữ kèm nói về mái (đã bỏ dấu); chữ khác là nét vẽ hay cốt sàn."""
_DECIMAL: Final = re.compile(r"\d[.,:]\d")
_ZOOM: Final = 2


def _slope_patch(head: tuple[float, float], way: Vec) -> Patch:
    """Ô chữ `(x0, y0, x1, y1)` cạnh cuống mũi tên: phía trên / bên phải."""
    x, y = round(head[0]) - _BACK * way[0], round(head[1]) - _BACK * way[1]
    if way[0]:
        return x - _HALF, y - _FAR, x + _HALF, y - _NEAR
    return x + _NEAR - 1, y - _HALF, x + _FAR - 1, y + _HALF


def _patches(rgb: NDArray[np.uint8]) -> Iterator[tuple[Patch, bool, bool]]:
    """`(ô chữ, chữ xoay dọc, là cốt)` cạnh mọi mũi tên rồi mọi đốm đặc không phải mũi tên."""
    heads = dict(arrows(rgb))
    for head, way in heads.items():
        yield _slope_patch(head, way), way[1] != 0, False
    dx0, dy0, dx1, dy1 = _LEVEL_BOX
    for x, y in solids(rgb):
        if (x, y) not in heads:
            yield (round(x) + dx0, round(y) + dy0, round(x) + dx1, round(y) + dy1), False, True


def _normal(text: str, level: bool) -> str | None:
    """Chữ dạng chuẩn của nhãn (`i = 30°`, `i = 2%`, `+6.900`); không đúng dạng → `None`. Dấu độ OCR hay mất hay đọc
    thành `℃`: không có `%` thì là độ."""
    if level:
        found = _LEVEL.search(text)
        return None if found is None else f"{found[1]}{found[2]}.{found[3]}"
    found = _SLOPE.search(text)
    return None if found is None else f"i = {found[1]}{'%' if found[2] == '%' else '°'}"


def roof_labels(rgb: NDArray[np.uint8], read_line: LineReader) -> tuple[TextPx, ...]:
    """Nhãn dốc cạnh mọi mũi tên và cốt cạnh mọi tam giác của trang; ô không đúng dạng bị bỏ.

    Chỉ gọi cho trang có hình mái (mỗi ô một lượt nhận dạng, cỡ 30-40 ô một trang A3). Kết quả được nối vào chữ của bộ
    dò; cốt đọc trùng do tầng dùng tự gộp.
    """
    out: list[TextPx] = []
    for patch, upright, level in _patches(rgb):
        text, confidence = _read(rgb, patch, upright, read_line)
        label = _normal(text, level)
        if label is None or confidence < _MIN_CONFIDENCE:
            continue
        if level:
            x0, y0, x1, y1 = patch
            below = (x0, y0 + _CAPTION_STEP, x1 + _CAPTION_MORE, y1 + _CAPTION_STEP)
            caption, sure = _read(rgb, below, False, read_line)
            label = f"{label} {caption}" if sure >= _MIN_CONFIDENCE and _ROOF in fold(caption) else label
        box = BoxPx(x_min=patch[0], y_min=patch[1], x_max=patch[2], y_max=patch[3])
        out.append(TextPx(text=label, box=box, confidence=min(confidence, 1.0)))
    return tuple(out)


def _read(rgb: NDArray[np.uint8], patch: Patch, upright: bool, read_line: LineReader) -> tuple[str, float]:
    """Nhận dạng một ô chữ, phóng to và xoay về nằm ngang; ô thò ra ngoài trang → `("", 0)`."""
    x0, y0, x1, y1 = patch
    if x0 < 0 or y0 < 0 or x1 > rgb.shape[1] or y1 > rgb.shape[0]:
        return "", 0.0
    part = rgb[y0:y1, x0:x1]
    if upright:
        part = np.asarray(cv2.rotate(part, cv2.ROTATE_90_CLOCKWISE), dtype=np.uint8)
    zoomed = cv2.resize(part, None, fx=_ZOOM, fy=_ZOOM, interpolation=cv2.INTER_CUBIC)
    return read_line(np.asarray(zoomed, dtype=np.uint8))


def with_roof_labels(texts: Sequence[TextPx], labels: Sequence[TextPx]) -> tuple[TextPx, ...]:
    """Chữ của bộ dò nối thêm nhãn mái. Cốt bộ dò đọc ở đúng ô một nhãn mà khác trị số thì bỏ, vì nó hay gộp cả nét cắt
    ngang vào chữ; nhưng nếu nó đúng dạng cốt và chắc hơn nhãn thì nhãn lấy trị số ấy. Cùng trị số thì giữ cả hai, tầng
    dùng coi là đọc hai lần."""
    kept, out = list(texts), []
    for label in labels:
        level = _LEVEL.match(label.text)
        clash = [] if level is None else [text for text in kept if _disputed(text, label.box, level[0])]
        kept = [text for text in kept if text not in clash]
        sure = [text for text in clash if _LEVEL.fullmatch(text.text) and text.confidence > label.confidence]
        if level is not None and sure:
            best = max(sure, key=lambda text: text.confidence)
            label = label.model_copy(update={"text": best.text + label.text[level.end() :]})
        out.append(label)
    return (*kept, *out)


def _disputed(text: TextPx, box: BoxPx, value: str) -> bool:
    """Chữ có số thập phân nằm trên ô nhãn cốt `box` mà không chứa trị số `value` của nhãn."""
    x, y = (text.box.x_min + text.box.x_max) / 2, (text.box.y_min + text.box.y_max) / 2
    inside = box.x_min <= x <= box.x_max and box.y_min <= y <= box.y_max
    return inside and value not in text.text and bool(_DECIMAL.search(text.text))
