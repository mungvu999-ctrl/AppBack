"""Hợp đồng số của SegFormer tường (B5-02 §C, khối [2]): hằng lát và chuẩn hoá ảnh vào.

Chỉ `numpy` — không `onnxruntime`, `torch`, `cv2` — để ranh giới nhập `apps.ml.walls.spec`
kiểm được ngay cả khi hai gói đó bị chặn (test process con). Các hằng ở đây **là** hợp đồng
với model B6-04a huấn luyện: đổi giá trị là đổi hợp đồng, không phải tinh chỉnh nội bộ.
"""

from typing import Final

import numpy as np
from numpy.typing import NDArray

__all__ = [
    "IMAGE_MEAN",
    "IMAGE_STD",
    "LOGITS_STRIDE",
    "PAD_VALUE",
    "SCALE_KEY",
    "TILE_OVERLAP_PX",
    "TILE_PX",
    "WALL_CLASS",
    "WALL_THICKNESS_M",
    "tile_origins",
    "to_model_input",
]

TILE_PX: Final = 1024
TILE_OVERLAP_PX: Final = 128
LOGITS_STRIDE: Final = 4
WALL_CLASS: Final = 1
PAD_VALUE: Final = 255
IMAGE_MEAN: Final = (0.485, 0.456, 0.406)
IMAGE_STD: Final = (0.229, 0.224, 0.225)
SCALE_KEY: Final = "px_per_metre"
"""Khoá metadata ONNX: cỡ bản vẽ (điểm ảnh mỗi mét) mà model đã học; model học ảnh đủ cỡ thì không khai."""
WALL_THICKNESS_M: Final = 0.22
"""Bề dày tường trung vị của trang (`2 x diện tích / chu vi` mặt nạ), để ước cỡ trang chưa biết tỉ lệ.

Đo 2026-12-30 trên 100 căn: 0,22 m, độ lệch chuẩn 17 %."""

_STEP_PX: Final = TILE_PX - TILE_OVERLAP_PX


def tile_origins(length: int) -> tuple[int, ...]:
    """Gốc lát dọc một cạnh dài `length`: `0, 896, 1792, …` tới khi lát chạm mép.

    Lát cuối dời về `max(0, length - TILE_PX)` để luôn phủ hết cạnh (khối [2]); cạnh
    ngắn hơn `TILE_PX` chỉ có một lát tại gốc — `stitch_mask` đệm `PAD_VALUE` cho nó.
    """
    if length <= TILE_PX:
        return (0,)
    origins: list[int] = []
    origin = 0
    while origin + TILE_PX < length:
        origins.append(origin)
        origin += _STEP_PX
    origins.append(length - TILE_PX)
    return tuple(origins)


def to_model_input(tile: NDArray[np.uint8]) -> NDArray[np.float32]:
    """Lát `(T, T, 3)` uint8 → `(1, 3, T, T)` float32, `(x/255 - mean) / std` theo kênh.

    Đúng chuẩn hoá ImageNet mà B6-04a dùng lúc huấn luyện (khối [2]); đổi `IMAGE_MEAN`/
    `IMAGE_STD` là đổi hợp đồng model, không phải tinh chỉnh nội bộ của bước này.

    Đổi trục trên uint8 rồi tính tại chỗ: mỗi phần tử vẫn đúng chuỗi float32 `/255 - mean / std`
    như trước nên trùng từng bit, chỉ bớt các bản sao trung gian.
    """
    mean = np.asarray(IMAGE_MEAN, dtype=np.float32)[:, None, None]
    std = np.asarray(IMAGE_STD, dtype=np.float32)[:, None, None]
    chw = np.transpose(tile, (2, 0, 1)).astype(np.float32, order="C")
    chw /= np.float32(255)
    chw -= mean
    chw /= std
    return chw[np.newaxis, ...]
