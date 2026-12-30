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
"""Hộp dài ≥ 2 lần bề dày là rõ hướng; ngắn hơn (cửa sổ hẹp trong tường dày, tường chéo) phải thấy tường ở đầu."""
_WALLED_MIN: Final = 0.5
"""Mặt nạ phủ ≥ nửa hộp: mô hình đã coi cửa sổ này là tường. Cũng là phần đầu hộp phải chạm tường."""
_END_PX: Final = 4
"""Bề rộng dải ngay ngoài đầu hộp để tìm tường: hộp hay ôm hụt mép 1-2 px."""


def _slices(box: BoxPx) -> _Slices:
    """Vùng ảnh của hộp (hàng, cột)."""
    return (
        slice(max(0, round(box.y_min)), max(0, round(box.y_max) + 1)),
        slice(max(0, round(box.x_min)), max(0, round(box.x_max) + 1)),
    )


def _walled(mask: Mask, rows: slice, cols: slice) -> bool:
    """Vùng có ≥ `_WALLED_MIN` điểm là tường; vùng rỗng (sát mép trang) → không."""
    part = mask[rows, cols]
    return bool(part.size) and float(part.mean()) >= _WALLED_MIN


def _in_wall(mask: Mask, rows: slice, cols: slice) -> bool:
    """Hộp nằm trong một đường tường: dẹt, hay chỉ **một** trục có tường nối vào đầu hộp.

    Hộp gần vuông mà cả hai trục (góc nhà) hay không trục nào (cửa sổ trên tường chéo) có tường thì không rõ hướng.
    """
    height, width = rows.stop - rows.start, cols.stop - cols.start
    if max(height, width) >= _FLAT * min(height, width):
        return True
    beside = [slice(max(0, cols.start - _END_PX), cols.start), slice(cols.stop, cols.stop + _END_PX)]
    above = [slice(max(0, rows.start - _END_PX), rows.start), slice(rows.stop, rows.stop + _END_PX)]
    return any(_walled(mask, rows, end) for end in beside) != any(_walled(mask, end, cols) for end in above)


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


def through_windows(
    walls: tuple[WallPx, ...], detections: Sequence[DetectionPx], page: PageRaster | None
) -> tuple[tuple[WallPx, ...], PageRaster | None]:
    """Lấp các hộp cửa sổ mà mặt nạ để trống rồi vector hoá lại; mọi cửa sổ đã là tường → trả nguyên đầu vào.

    Tường của mọi trang đều dựng từ chính mặt nạ này (`apps.ml.walls.tasks`) nên dựng lại không mất nguồn nào khác.
    Độ tin không vượt tường gốc: đường lùi cổ điển bị kẹp trần thì tường dựng lại cũng vậy.
    """
    if page is None or not walls or page.gray.shape != page.walls.shape:
        return walls, page
    windows = [_slices(det.box) for det in detections if det.label == "window"]
    gaps = [at for at in windows if not _walled(page.walls, *at) and _in_wall(page.walls, *at)]
    if not gaps:
        return walls, page
    mask = page.walls.copy()
    for rows, cols in gaps:
        mask[rows, cols] = True
    trust = max(wall.confidence for wall in walls)
    segments = keep_longest(vectorize_with_stats(mask, page.gray).walls, MAX_WALLS)
    redrawn = tuple(wall for seg in segments if (wall := _to_px(seg, trust)))
    return redrawn, replace(page, walls=mask)
