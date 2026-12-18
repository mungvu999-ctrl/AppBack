"""Test `apps.ml.walls.spec`: gốc lát, chuẩn hoá ảnh vào, ranh giới nhập (khối [2], [8])."""

import subprocess
import sys

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.ml.walls.spec import IMAGE_MEAN, IMAGE_STD, TILE_PX, tile_origins, to_model_input


def test_tile_origins__short_edge_single_tile() -> None:
    assert tile_origins(600) == (0,)


def test_tile_origins__edge_equals_tile() -> None:
    assert tile_origins(TILE_PX) == (0,)


def test_tile_origins__long_edge_last_shifted() -> None:
    assert tile_origins(2000) == (0, 896, 976)


def test_to_model_input__shape_dtype_value() -> None:
    tile = np.zeros((TILE_PX, TILE_PX, 3), dtype=np.uint8)
    tile[..., 0] = 255
    out = to_model_input(tile)
    assert out.shape == (1, 3, TILE_PX, TILE_PX)
    assert out.dtype == np.float32
    expected_red = (1.0 - IMAGE_MEAN[0]) / IMAGE_STD[0]
    expected_green = (0.0 - IMAGE_MEAN[1]) / IMAGE_STD[1]
    assert np.isclose(out[0, 0, 0, 0], expected_red)
    assert np.isclose(out[0, 1, 0, 0], expected_green)


def _old_to_model_input(tile: NDArray[np.uint8]) -> NDArray[np.float32]:
    """Bản tham chiếu: `to_model_input` trước khi đổi trục trên uint8 (ec6d40d6), để so trùng từng bit."""
    mean = np.asarray(IMAGE_MEAN, dtype=np.float32)
    std = np.asarray(IMAGE_STD, dtype=np.float32)
    normalized = (tile.astype(np.float32) / 255.0 - mean) / std
    chw = np.transpose(normalized, (2, 0, 1))
    return chw[np.newaxis, ...].astype(np.float32)


def _bit_exact_tiles() -> list[NDArray[np.uint8]]:
    """Lát ngẫu nhiên (cố định hạt giống), lát 1x1, 1xN, không vuông, toàn 0, toàn 255, đủ 256 giá trị."""
    rng = np.random.default_rng(20261218)
    tiles = [rng.integers(0, 256, (h, w, 3), dtype=np.uint8) for h, w in ((1, 1), (1, 50), (50, 1), (64, 33), (96, 96))]
    tiles += [np.zeros((16, 24, 3), dtype=np.uint8), np.full((24, 16, 3), 255, dtype=np.uint8)]
    tiles += [np.repeat(np.arange(256, dtype=np.uint8), 3).reshape(16, 16, 3)]
    # Lát là lát cắt không liền bộ nhớ của trang lớn hơn, như `segformer` cắt trang.
    tiles += [rng.integers(0, 256, (80, 120, 3), dtype=np.uint8)[5:69, 7:71]]
    return tiles


@pytest.mark.parametrize("index", range(9))
def test_to_model_input__bit_identical_to_reference(index: int) -> None:
    """Mọi lát biên và ngẫu nhiên: trùng từng bit với bản cũ, ra mảng liền bộ nhớ C."""
    tile = _bit_exact_tiles()[index]
    new, old = to_model_input(tile), _old_to_model_input(tile)
    assert new.dtype == old.dtype == np.float32
    assert new.shape == old.shape
    assert new.flags.c_contiguous
    assert np.array_equal(new.view(np.uint32), old.view(np.uint32))


def test_spec_module__importable_when_onnxruntime_and_torch_blocked() -> None:
    """Ranh giới `apps.ml.walls.spec` chỉ `numpy`: chặn `onnxruntime`, `torch` ở tiến trình con vẫn nhập được."""
    script = "import sys; sys.modules['onnxruntime'] = None; sys.modules['torch'] = None; import apps.ml.walls.spec"
    result = subprocess.run(  # noqa: S603 — lệnh cố định, chạy chính Python của venv
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
