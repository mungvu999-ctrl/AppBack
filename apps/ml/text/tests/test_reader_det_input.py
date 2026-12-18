"""PERF-20: tiền xử lý bộ dò bằng bảng tra trùng từng bit với wheel."""

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.ml.text.reader import _det_input, _detector


def _tiles() -> list[NDArray[np.uint8]]:
    """Lát đủ 256 mức ở mỗi kênh (lệch nhau), lát ngẫu nhiên khổ lát thật, lát mép, lát nhỏ phải phóng, 1x1."""
    rng = np.random.default_rng(20)
    levels = np.arange(256, dtype=np.uint8)
    every_level = np.stack([np.tile(np.roll(levels, 85 * channel), (64, 1)) for channel in range(3)], axis=2)
    return [
        np.ascontiguousarray(every_level),
        rng.integers(0, 256, (1600, 1600, 3), dtype=np.uint8),
        rng.integers(0, 256, (653, 862, 3), dtype=np.uint8),
        rng.integers(0, 256, (5, 7, 3), dtype=np.uint8),
        np.full((1, 1, 3), 255, dtype=np.uint8),
        np.zeros((40, 1600, 3), dtype=np.uint8),
    ]


@pytest.mark.parametrize("index", range(len(_tiles())))
def test_det_input_is_bit_identical_to_wheel_preprocess(index: int) -> None:
    """Bảng tra cho đúng từng bit tensor `DetPreProcess.__call__` của wheel, kể cả khổ và dtype."""
    tile = _tiles()[index]
    detector = _detector()
    expected = detector.get_preprocess(max(tile.shape[:2]))(tile)
    got = _det_input(detector, tile)
    assert got is not None
    assert expected.dtype == got.dtype == np.float32
    assert expected.shape == got.shape
    assert np.array_equal(expected.view(np.uint32), got.view(np.uint32))
