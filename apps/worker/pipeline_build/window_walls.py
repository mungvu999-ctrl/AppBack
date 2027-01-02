"""Tường chạy liền qua cửa sổ, dù mô hình tường nào dựng mặt nạ.

Bộ dữ liệu huấn luyện quy ước khác nhau: có mô hình tô cửa sổ là tường, có mô hình dừng tường ở mép cửa sổ. Dừng ở
mép thì giữa hai cửa sổ chỉ còn mẩu trụ, vector hoá thành đoạn ngang tường hay mất hẳn, và cửa sổ không còn tường để
gắn. Các bước dựng sau chỉ biết **một** quy ước (tường liền qua cửa sổ), nên khác biệt được xoá ngay ở đầu vào.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Final

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from apps.worker.pipeline_build.residual import PageRaster
from packages.ml_contracts.artifacts import MAX_WALLS, BoxPx, DetectionPx, PointPx, WallPx
from packages.vision.walls.types import WallSegment
from packages.vision.walls.vectorize import keep_longest, vectorize_with_stats

__all__ = ["through_windows"]

Mask = NDArray[np.bool_]
_Slices = tuple[slice, slice]

_FLAT: Final = 2.0
"""Hộp dài ≥ 2 lần bề dày là rõ hướng; ngắn hơn (cửa sổ hẹp trong tường dày, tường chéo) thì xem tường ở cả hai trục."""
_WALLED_MIN: Final = 0.5
"""Mặt nạ phủ ≥ nửa hộp: mô hình đã coi cửa sổ này là tường. Cũng là phần đầu hộp phải chạm tường."""
_END_PX: Final = 4
"""Bề rộng dải ngay ngoài hộp để tìm tường: hộp hay ôm hụt mép vài px."""


def _slices(box: BoxPx) -> _Slices:
    """Vùng ảnh của hộp (hàng, cột)."""
    return (
        slice(max(0, round(box.y_min)), max(0, round(box.y_max) + 1)),
        slice(max(0, round(box.x_min)), max(0, round(box.x_max) + 1)),
    )


def _walled(part: Mask) -> bool:
    """Vùng có ≥ `_WALLED_MIN` điểm là tường; vùng rỗng (sát mép trang) → không."""
    return bool(part.size) and float(part.mean()) >= _WALLED_MIN


def _in_wall(mask: Mask, rows: slice, cols: slice) -> bool:
    """Hộp thuộc một đường tường: dẹt và chạm tường, hay gần vuông mà chỉ **một** trục có tường nối vào đầu hộp.

    Hộp dẹt không chạm gì là nhận nhầm ngoài căn hộ (sơ đồ vị trí, chú giải): lấp nó là dựng thêm một bức tường lạ.
    Hộp gần vuông mà cả hai trục (góc nhà) hay không trục nào (cửa sổ trên tường chéo) có tường thì không rõ hướng.
    """
    top, left = max(0, rows.start - _END_PX), max(0, cols.start - _END_PX)
    height, width = rows.stop - rows.start, cols.stop - cols.start
    if max(height, width) >= _FLAT * min(height, width):
        return bool(mask[top : rows.stop + _END_PX, left : cols.stop + _END_PX].any())
    beside = [slice(left, cols.start), slice(cols.stop, cols.stop + _END_PX)]
    above = [slice(top, rows.start), slice(rows.stop, rows.stop + _END_PX)]
    return any(_walled(mask[rows, end]) for end in beside) != any(_walled(mask[end, cols]) for end in above)


def _to_px(seg: WallSegment, trust: float) -> WallPx | None:
    """Đoạn vector hoá → `WallPx`, tin không quá `trust`; đoạn suy biến → `None`."""
    try:
        return WallPx(
            start=PointPx(x=seg.start[0], y=seg.start[1]),
            end=PointPx(x=seg.end[0], y=seg.end[1]),
            thickness_px=seg.thickness_px,
            confidence=min(seg.confidence, trust),
            sagitta_px=seg.sagitta_px,
        )
    except ValidationError:
        return None


def _filled(mask: Mask, waiting: Sequence[_Slices]) -> Mask:
    """Mặt nạ đã lấp các hộp thuộc tường (`_in_wall`), rồi các hộp chạm hộp vừa lấp (dãy cửa sổ liền nhau)."""
    mask = mask.copy()
    while found := [at for at in waiting if _in_wall(mask, *at)]:
        for rows, cols in found:
            mask[rows, cols] = True
        waiting = [at for at in waiting if at not in found]
    return mask


def through_windows(
    walls: tuple[WallPx, ...], detections: Sequence[DetectionPx], page: PageRaster | None
) -> tuple[tuple[WallPx, ...], PageRaster | None]:
    """Lấp các hộp cửa sổ mà mặt nạ để trống rồi vector hoá lại; đa số cửa sổ đã là tường → trả nguyên đầu vào.

    Vài cửa sổ sót lẻ không phải quy ước của mô hình; vẽ lại cả trang vì chúng làm xê dịch những tường đang đúng.

    Tường của mọi trang đều dựng từ chính mặt nạ này (`apps.ml.walls.tasks`) nên dựng lại không mất nguồn nào khác.
    Độ tin không vượt tường gốc: đường lùi cổ điển bị kẹp trần thì tường dựng lại cũng vậy.
    """
    if page is None or not walls or page.gray.shape != page.walls.shape:
        return walls, page
    windows = [_slices(det.box) for det in detections if det.label == "window"]
    empty = [at for at in windows if not _walled(page.walls[at])]
    mask = _filled(page.walls, empty)
    if sum(_walled(mask[at]) for at in empty) <= len(windows) - len(empty):
        return walls, page
    trust = max(wall.confidence for wall in walls)
    segments = keep_longest(vectorize_with_stats(mask, page.gray).walls, MAX_WALLS)
    redrawn = tuple(wall for seg in segments if (wall := _to_px(seg, trust)))
    return redrawn, replace(page, walls=mask)
