"""Test `apps.ml.walls.segformer`: ghép lát, kiểm hợp đồng ONNX, hiệu năng (khối [2], [8])."""

import logging
import time

import cv2
import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]  # onnxruntime 1.30 không có py.typed
import pytest
from numpy.typing import NDArray

from apps.ml.walls import segformer
from apps.ml.walls.segformer import SegformerOnnxSegmenter
from apps.ml.walls.spec import IMAGE_MEAN, IMAGE_STD, LOGITS_STRIDE, TILE_PX
from apps.ml.walls.tests.onnx_fixtures import (
    GRAY_WALL,
    make_pair_segformer,
    make_runtime_broken_segformer,
    make_threshold_segformer,
    make_two_input_segformer,
    make_wrong_input_segformer,
    make_wrong_output_segformer,
)
from packages.messaging.tasks import PermanentError
from packages.ml_contracts.synthetic import render_plan

_LOGGER = logging.getLogger(__name__)


def _session(data: bytes) -> ort.InferenceSession:
    return ort.InferenceSession(data, providers=["CPUExecutionProvider"])


def _segmenter() -> SegformerOnnxSegmenter:
    return SegformerOnnxSegmenter(_session(make_threshold_segformer()))


def _wall_image(height: int, width: int, thickness: int) -> tuple[NDArray[np.uint8], NDArray[np.bool_]]:
    """Nền sáng, một tường ngang tối `thickness` px giữa ảnh, cùng mặt nạ vẽ tham chiếu."""
    pixels = np.full((height, width, 3), 240, dtype=np.uint8)
    truth = np.zeros((height, width), dtype=np.bool_)
    y0 = (height // 2 - thickness // 2) // LOGITS_STRIDE * LOGITS_STRIDE
    pixels[y0 : y0 + thickness, :] = 20
    truth[y0 : y0 + thickness, :] = True
    return pixels, truth


def _reference_mask(pixels: NDArray[np.uint8]) -> NDArray[np.bool_]:
    """Cùng công thức ngưỡng của model tí hon, tính thẳng trên cả ảnh — không ghép lát."""
    mean = np.asarray(IMAGE_MEAN, dtype=np.float32)
    std = np.asarray(IMAGE_STD, dtype=np.float32)
    normalized = (pixels.astype(np.float32) / 255.0 - mean) / std
    channel_mean = normalized.mean(axis=2)
    height, width = channel_mean.shape
    pooled_h, pooled_w = height // LOGITS_STRIDE, width // LOGITS_STRIDE
    cropped = channel_mean[: pooled_h * LOGITS_STRIDE, : pooled_w * LOGITS_STRIDE]
    pooled = cropped.reshape(pooled_h, LOGITS_STRIDE, pooled_w, LOGITS_STRIDE).mean(axis=(1, 3))
    diff = -2.0 * pooled
    diff_full = cv2.resize(diff, (width, height), interpolation=cv2.INTER_LINEAR)
    return diff_full > 0.0


def test_segment__matches_reference_and_drawn_wall() -> None:
    pixels, truth = _wall_image(1900, 2500, 16)
    mask = _segmenter().segment(pixels)
    reference = _reference_mask(pixels)
    mismatch_ratio = np.count_nonzero(mask != reference) / mask.size
    assert mismatch_ratio <= 0.005
    union = np.count_nonzero(mask | truth)
    iou = np.count_nonzero(mask & truth) / union
    assert iou >= 0.9


def test_segment__small_image_matches_input_shape() -> None:
    pixels, _ = _wall_image(400, 600, 8)
    mask = _segmenter().segment(pixels)
    assert mask.shape == (400, 600)


def test_segment__stride2_output_matches_drawn_wall() -> None:
    pixels, truth = _wall_image(1900, 2500, 16)
    mask = SegformerOnnxSegmenter(_session(make_threshold_segformer(stride=2))).segment(pixels)
    assert mask.shape == truth.shape
    assert np.count_nonzero(mask & truth) / np.count_nonzero(mask | truth) >= 0.9


def test_init__rejects_wrong_input_shape() -> None:
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(make_wrong_input_segformer()))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


def test_init__rejects_wrong_output_class_count() -> None:
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(make_wrong_output_segformer()))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


def test_init__rejects_two_inputs() -> None:
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(make_two_input_segformer()))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


def test_segment__maps_runtime_error_to_model_format_unsupported() -> None:
    segmenter = SegformerOnnxSegmenter(_session(make_runtime_broken_segformer()))
    with pytest.raises(PermanentError) as excinfo:
        segmenter.segment(np.full((TILE_PX, TILE_PX, 3), 128, dtype=np.uint8))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


@pytest.fixture
def seen_sizes(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Khổ `(cao, rộng)` của trang ở mỗi lượt ghép lát."""
    sizes: list[tuple[int, int]] = []
    stitch = segformer.stitch_mask

    def spy(pixels: NDArray[np.uint8], run_tile: segformer.RunTile) -> NDArray[np.bool_]:
        sizes.append((pixels.shape[0], pixels.shape[1]))
        return stitch(pixels, run_tile)

    monkeypatch.setattr(segformer, "stitch_mask", spy)
    return sizes


# Tường 44 px / 0,22 m = 200 px/m: cỡ học 100 → thu 0,5; 145 → chưa quá 1,5 lần; 400 → không phóng; 20 → chặn ở 0,25.
@pytest.mark.parametrize(
    ("scale", "factor"), [(None, None), ("100", 0.5), ("145", None), ("400", None), ("20", 0.25), ("125", 0.625)]
)
def test_segment__page_resized_to_trained_scale(
    seen_sizes: list[tuple[int, int]], scale: str | None, factor: float | None
) -> None:
    pixels, truth = _wall_image(1200, 1600, 44)
    mask = SegformerOnnxSegmenter(_session(make_threshold_segformer(scale=scale))).segment(pixels)
    assert seen_sizes[0] == (1200, 1600)
    if factor is None:
        assert len(seen_sizes) == 1
    else:
        assert seen_sizes[1] == pytest.approx((1200 * factor, 1600 * factor), rel=0.05)
    assert mask.shape == truth.shape
    assert np.count_nonzero(mask & truth) / np.count_nonzero(mask | truth) >= 0.8


def test_segment__blank_page_runs_once(seen_sizes: list[tuple[int, int]]) -> None:
    blank = np.full((500, 700, 3), 255, dtype=np.uint8)
    mask = SegformerOnnxSegmenter(_session(make_threshold_segformer(scale="100"))).segment(blank)
    assert not mask.any()
    assert seen_sizes == [(500, 700)]


@pytest.mark.parametrize(("lost", "expect_first"), [(0.05, False), (0.15, True)])
def test_segment__keeps_first_pass_when_shrunk_page_loses_walls(
    monkeypatch: pytest.MonkeyPatch, lost: float, expect_first: bool
) -> None:
    stitch = segformer.stitch_mask

    def lossy(pixels: NDArray[np.uint8], run_tile: segformer.RunTile) -> NDArray[np.bool_]:
        mask = stitch(pixels, run_tile)
        if pixels.shape[1] < 1600:
            mask[:, : round(pixels.shape[1] * lost)] = False
        return mask

    monkeypatch.setattr(segformer, "stitch_mask", lossy)
    pixels, _ = _wall_image(1200, 1600, 44)
    mask = SegformerOnnxSegmenter(_session(make_threshold_segformer(scale="100"))).segment(pixels)
    assert mask[:, 5].any() == expect_first


@pytest.mark.parametrize("scale", ["", "abc", "nan", "inf", "-100", "0", "19.9", "501"])
def test_init__rejects_bad_scale_metadata(scale: str) -> None:
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(make_threshold_segformer(scale=scale)))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


def test_init__rejects_metadata_that_is_not_utf8() -> None:
    data = make_threshold_segformer(scale="123456")
    assert data.count(b"123456") == 1
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(data.replace(b"123456", b"\xff\xfe\xff\xfe\xff\xfe")))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


# Tường 44 px / 0,22 m ≈ 195 px/m: cỡ học 185 → nhánh trang lớn, 205 → nhánh trang nhỏ, 100 → trang lớn và thu lại.
@pytest.mark.parametrize(
    ("scale", "thickness", "large", "passes"),
    [("185", 44, True, 2), ("205", 44, False, 1), ("100", 44, True, 3), ("185", 0, False, 1)],
    ids=["large", "small", "large-shrunk", "blank"],
)
def test_segment__pair_picks_branch_by_page_scale(
    seen_sizes: list[tuple[int, int]],
    caplog: pytest.LogCaptureFixture,
    scale: str,
    thickness: int,
    large: bool,
    passes: int,
) -> None:
    pixels, truth = _wall_image(1200, 1600, thickness)
    pixels[200:244] = GRAY_WALL
    with caplog.at_level(logging.INFO, logger=segformer.__name__):
        mask = SegformerOnnxSegmenter(_session(make_pair_segformer(scale=scale))).segment(pixels)
    assert (mask[222].mean() > 0.9) == large
    assert mask[222].any() == large
    assert np.count_nonzero(mask & truth) >= 0.9 * np.count_nonzero(truth)
    assert len(seen_sizes) == passes
    assert [vars(record)["branch"] for record in caplog.records] == ["large" if large else "small"]


@pytest.mark.parametrize(("lost", "expect_large"), [(0.32, True), (0.35, False)])
def test_segment__pair_falls_back_when_large_page_branch_loses_walls(
    monkeypatch: pytest.MonkeyPatch, lost: float, expect_large: bool
) -> None:
    run = SegformerOnnxSegmenter._mask

    def lossy(self: SegformerOnnxSegmenter, image: NDArray[np.uint8], *, large: bool = True) -> NDArray[np.bool_]:
        mask = run(self, image, large=large)
        if large:
            mask[:, : round(image.shape[1] * lost)] = False
        return mask

    monkeypatch.setattr(SegformerOnnxSegmenter, "_mask", lossy)
    pixels, _ = _wall_image(1200, 1600, 44)
    mask = SegformerOnnxSegmenter(_session(make_pair_segformer(scale="145"))).segment(pixels)
    assert mask[:, 5].any() != expect_large


@pytest.mark.parametrize(("switch_shape", "scale"), [([], None), ([1], "100")], ids=["no-scale", "switch-not-scalar"])
def test_init__rejects_bad_pair(switch_shape: list[int], scale: str | None) -> None:
    with pytest.raises(PermanentError) as excinfo:
        SegformerOnnxSegmenter(_session(make_pair_segformer(scale=scale, switch_shape=switch_shape)))
    assert excinfo.value.code == "MODEL_FORMAT_UNSUPPORTED"


def test_page_factor__closed_walls_count_both_faces() -> None:
    """Tường khép kín quanh nhà: chu vi gồm cả mặt trong, không thì bề dày đọc ra gấp đôi."""
    ring = np.zeros((1200, 1200), dtype=np.bool_)
    ring[100:1100, 100:1100] = True
    ring[144:1056, 144:1056] = False
    assert segformer._page_factor(ring, 100) == pytest.approx(0.5, rel=0.05)


@pytest.mark.perf
def test_segment__full_page_under_30_seconds() -> None:
    segmenter = _segmenter()
    warmup_start = time.perf_counter()
    segmenter.segment(np.full((TILE_PX, TILE_PX, 3), 200, dtype=np.uint8))
    _LOGGER.info("warmup_seconds=%.3f", time.perf_counter() - warmup_start)

    plan = render_plan(1, width_px=7745, height_px=5164)
    start = time.perf_counter()
    segmenter.segment(plan.pixels)
    elapsed = time.perf_counter() - start
    _LOGGER.info("segment_page_seconds=%.3f", elapsed)
    assert elapsed < 30.0
