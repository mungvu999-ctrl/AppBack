"""Bộ tách tường SegFormer chạy qua ONNX: ghép lát và `WallSegmenter` (B5-02 §C, khối [2]).

`stitch_mask` ở đây, không ở `spec.py`, vì nó cần `cv2.resize` để phóng hiệu logit 256/512→1024
(`spec.py` chỉ `numpy`, khối [2]). Không vòng Python theo điểm ảnh (K28): mọi vòng chỉ theo
lát, phần phóng và cộng dồn đều là thao tác mảng numpy/`cv2`.
"""

import logging
from collections.abc import Callable
from typing import Final, cast

import cv2
import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]  # onnxruntime 1.30 không có py.typed
from numpy.typing import NDArray

from apps.ml.runtime.errors import MODEL_FORMAT_UNSUPPORTED, ORT_ERRORS
from apps.ml.walls.spec import (
    LOGITS_STRIDE,
    PAD_VALUE,
    SCALE_KEY,
    TILE_PX,
    WALL_CLASS,
    WALL_THICKNESS_M,
    tile_origins,
    to_model_input,
)
from packages.messaging.run_cancel import checkpoint
from packages.messaging.tasks import PermanentError
from packages.ml_contracts.ports import RgbImage

__all__ = ["SegformerOnnxSegmenter", "stitch_mask"]

_log: Final = logging.getLogger(__name__)

_INPUT_SHAPE: Final = [1, 3, TILE_PX, TILE_PX]
# Bước 4 (SegFormer gốc) hoặc 2 (decoder có nhánh chi tiết, docs/seg-kien-truc gói A); ghép lát phóng về TILE_PX
_OUTPUT_SHAPES: Final = tuple([1, 2, TILE_PX // stride, TILE_PX // stride] for stride in (LOGITS_STRIDE, 2))

_SCALE_RANGE: Final = (20.0, 500.0)
"""Cỡ học (px/m) mà model được phép khai; ngoài khoảng này là metadata hỏng."""
_FACTOR_MIN: Final = 0.25
"""Thu trang nhỏ nhất. Không phóng to: đo CubiCasa, FloorPlanCAD lúc lợi lúc hại mà tốn thêm lát."""
_OVERSIZE_MIN: Final = 1.5
"""Trang to hơn cỡ học quá ngần này mới thu và chạy lại: IoU gần như phẳng trong 80-130 px/m, bề dày ước lệch 17 %."""
_KEPT_MIN: Final = 0.9
"""Lượt thu nhỏ phải giữ ≥ 90 % tường lượt đầu; mất nhiều hơn là trang vốn tường dày (cột, vách bê tông), không phải
trang to. Đo 500 trang FloorPlanCAD: các trang rớt dưới ngưỡng đều xấu đi, có trang mất sạch tường."""

_PAIR_KEPT_MIN: Final = 2 / 3
"""Model ghép: nhánh trang lớn phải giữ ≥ 2/3 tường nhánh kia, không thì dùng nhánh kia. Phần thiếu bình thường là ô
cửa sổ (100 căn thật: 97 căn mất dưới 30 %); bản CAD nét mảnh nhiều màu mất hẳn tường (45 trang FloorPlanCAD)."""

type RunTile = Callable[[NDArray[np.float32]], NDArray[np.float32]]


def _unsupported() -> PermanentError:
    """Lỗi chung của mọi model không khớp hợp đồng suy luận (không tiết lộ chi tiết)."""
    return PermanentError(MODEL_FORMAT_UNSUPPORTED)


def stitch_mask(pixels: RgbImage, run_tile: RunTile) -> NDArray[np.bool_]:
    """Ghép mặt nạ tường cỡ ảnh từ các lát `TILE_PX` chồng mép (khối [2] "Ghép lát").

    Mỗi lát: đệm `PAD_VALUE` nếu chạm mép ảnh → `to_model_input` → `run_tile` → hiệu logit
    (lớp `WALL_CLASS` trừ lớp còn lại) phóng về `TILE_PX` bằng nội suy song tuyến →
    cộng dồn vào mảng cỡ ảnh, kèm bộ đếm lát phủ mỗi điểm. Mask cuối = trung bình hiệu > 0.
    """
    height, width = pixels.shape[:2]
    other_class = 1 - WALL_CLASS
    accum = np.zeros((height, width), dtype=np.float32)
    counts = np.zeros((height, width), dtype=np.float32)
    for y0 in tile_origins(height):
        for x0 in tile_origins(width):
            checkpoint()  # K-24: lượt bị huỷ thì dừng giữa hai lát, không chạy hết trang
            tile_h = min(TILE_PX, height - y0)
            tile_w = min(TILE_PX, width - x0)
            tile = np.full((TILE_PX, TILE_PX, 3), PAD_VALUE, dtype=np.uint8)
            tile[:tile_h, :tile_w] = pixels[y0 : y0 + tile_h, x0 : x0 + tile_w]
            logits = run_tile(to_model_input(tile))
            diff = logits[0, WALL_CLASS] - logits[0, other_class]
            diff_full = cv2.resize(diff, (TILE_PX, TILE_PX), interpolation=cv2.INTER_LINEAR)
            accum[y0 : y0 + tile_h, x0 : x0 + tile_w] += diff_full[:tile_h, :tile_w]
            counts[y0 : y0 + tile_h, x0 : x0 + tile_w] += 1.0
    return (accum / counts) > 0.0


def _trained_scale(session: ort.InferenceSession) -> float | None:
    """Cỡ học `SCALE_KEY` (px/m) trong metadata, `None` khi model không khai.

    Metadata là dữ liệu của model **không tin**: không phải số hay ngoài `_SCALE_RANGE` (kể cả NaN) →
    `MODEL_FORMAT_UNSUPPORTED`.
    """
    try:  # đọc metadata không phải UTF-8 cũng là `ValueError` (`UnicodeDecodeError`)
        raw = session.get_modelmeta().custom_metadata_map.get(SCALE_KEY)
        if raw is None:
            return None
        scale = float(raw)
    except ValueError as exc:
        raise _unsupported() from exc
    if not _SCALE_RANGE[0] <= scale <= _SCALE_RANGE[1]:
        raise _unsupported()
    return scale


def _page_px_per_m(mask: NDArray[np.bool_]) -> float:
    """Cỡ trang (px/m) ước từ mặt nạ tường; 0 khi không có tường.

    Bước tường chạy trước bước tỉ lệ nên chưa biết px/m: lấy bề dày tường (`2 x diện tích / chu vi`) chia
    `WALL_THICKNESS_M`.
    """
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    perimeter = sum(cv2.arcLength(contour, True) for contour in contours)
    return 0.0 if perimeter == 0 else 2 * np.count_nonzero(mask) / perimeter / WALL_THICKNESS_M


def _page_factor(mask: NDArray[np.bool_], trained_px_per_m: float) -> float:
    """Hệ số thu trang về cỡ học theo mặt nạ lượt đầu; 1 = giữ nguyên.

    Trang không to quá `_OVERSIZE_MIN` hay không có tường → 1.
    """
    page_px_per_m = _page_px_per_m(mask)
    if page_px_per_m == 0:
        return 1.0
    factor = max(_FACTOR_MIN, trained_px_per_m / page_px_per_m)
    return factor if factor * _OVERSIZE_MIN < 1 else 1.0


class SegformerOnnxSegmenter:
    """`WallSegmenter` (`packages.ml_contracts.ports`) chạy trên phiên ONNX SegFormer.

    Bất biến: hình vào/ra của phiên đã kiểm **lúc dựng**, nên `segment` không bao giờ gặp
    hình lạ; mọi lỗi `onnxruntime` lúc chạy (`ORT_ERRORS`, B5-01) là `PermanentError` có mã,
    không `except Exception` (R-16). Không dựa vào tên vào/ra (khối [2]).
    """

    def __init__(self, session: ort.InferenceSession) -> None:
        """Vào `float32` hình `[1, 3, 1024, 1024]`, đúng 1 ra hình `[1, 2, 256, 256]` hay `[1, 2, 512, 512]`.

        Model ghép có thêm một vào `bool` vô hướng: đúng = nhánh trang lớn (từ cỡ học trở lên), sai = nhánh trang nhỏ.
        Một công tắc chứ không phải hai đầu ra: ORT chạy cả hai nhánh dù chỉ hỏi một đầu ra, tốn gấp đôi giờ và VRAM.
        Model ghép buộc khai `SCALE_KEY`. Sai → `MODEL_FORMAT_UNSUPPORTED`, không suy đoán thêm.
        """
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if (
            len(inputs) not in (1, 2)
            or inputs[0].type != "tensor(float)"
            or list(inputs[0].shape) != _INPUT_SHAPE
            or any(switch.type != "tensor(bool)" or list(switch.shape) for switch in inputs[1:])
            or len(outputs) != 1
            or outputs[0].type != "tensor(float)"
            or list(outputs[0].shape) not in _OUTPUT_SHAPES
        ):
            raise _unsupported()
        self._session = session
        self._input = inputs[0].name
        self._output = outputs[0].name
        self._switch = inputs[1].name if len(inputs) == 2 else None
        self._trained_px_per_m = _trained_scale(session)
        if self._switch is not None and self._trained_px_per_m is None:
            raise _unsupported()

    def _mask(self, image: RgbImage, *, large: bool = True) -> NDArray[np.bool_]:
        """Mặt nạ tường của cả trang; model ghép chạy nhánh trang lớn hay trang nhỏ theo `large`."""
        switch = {} if self._switch is None else {self._switch: np.array(large)}

        def run_tile(x: NDArray[np.float32]) -> NDArray[np.float32]:
            try:
                return cast(NDArray[np.float32], self._session.run([self._output], {self._input: x, **switch})[0])
            except ORT_ERRORS as exc:
                raise _unsupported() from exc

        return stitch_mask(image, run_tile)

    def segment(self, image: RgbImage) -> NDArray[np.bool_]:
        """Ảnh trang → mặt nạ tường cùng khổ, qua `stitch_mask` quanh `session.run`.

        Model ghép: nhánh trang nhỏ xem trước; trang dưới cỡ học, hay nhánh trang lớn làm mất tường (`_PAIR_KEPT_MIN`),
        thì dùng nó.
        """
        if self._switch is None or self._trained_px_per_m is None:
            return self._large_page_mask(image)
        mask, branch = self._mask(image, large=False), "small"
        page_px_per_m = _page_px_per_m(mask)
        if page_px_per_m >= self._trained_px_per_m:
            large = self._large_page_mask(image)
            if np.count_nonzero(mask & large) >= _PAIR_KEPT_MIN * np.count_nonzero(mask):
                mask, branch = large, "large"
        _log.info("wall_pair_branch", extra={"branch": branch, "page_px_per_m": round(page_px_per_m, 1)})
        return mask

    def _large_page_mask(self, image: RgbImage) -> NDArray[np.bool_]:
        """Mặt nạ của model đơn, hay của nhánh trang lớn.

        Model khai cỡ học (`SCALE_KEY`) mà trang to hơn hẳn: chạy lại trên trang đã thu rồi đưa mặt nạ về khổ gốc;
        lượt ấy mất tường (`_KEPT_MIN`) thì giữ lượt đầu.
        """
        mask = self._mask(image)
        factor = 1.0 if self._trained_px_per_m is None else _page_factor(mask, self._trained_px_per_m)
        if factor == 1.0:
            return mask
        height, width = mask.shape
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        shrunk = np.asarray(cv2.resize(image, size, interpolation=cv2.INTER_AREA), np.uint8)
        walls = self._mask(shrunk).astype(np.float32)
        resized = cv2.resize(walls, (width, height), interpolation=cv2.INTER_LINEAR) > 0.5
        kept = np.count_nonzero(mask & resized) >= _KEPT_MIN * np.count_nonzero(mask)
        return resized if kept else mask
