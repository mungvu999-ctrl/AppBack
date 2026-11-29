"""Bộ chuyển lớp tầng (mm) → `FloorObservation` và chồng hai tầng từ lớp của pipeline (NHA-11a, nợ NO-522).

Dữ liệu tổng hợp: căn nhà mẫu của `packages/testing/factories/stacking.py`, tầng trên là bản dời của tầng dưới, nên
đáp án đúng biết trước. Chưa đo trên tầng thật ở đây (xem `changes/NHA-11a.md`).
"""

import numpy as np
import pytest

from packages.domain.spatial.model import SpatialLayer
from packages.testing.factories.stacking import house, wall
from packages.vision.stacking.floors import MAX_SIDE_MM, MM_PER_PX, Frame, frame, observe, stack_floors

LOW, UP = "L-0000000001", "L-0000000002"


def test_frame_covers_both_floors_with_a_margin() -> None:
    """Khung chung = hộp đường tâm tường của mọi tầng nới 1 m mỗi phía, lưới 25 mm/px."""
    lower, _ = house(LOW)
    upper, _ = house(UP, dx=-1000, dy=500, suffix="U")
    # x: -1000…12000, y: 0…9500 → nới 1 m: 15 000 x 11 500 mm
    assert frame(lower, upper) == Frame(x0=-2000.0, y0=-1000.0, width_px=601, height_px=461)


def test_frame_refuses_floors_without_walls_or_too_large() -> None:
    """Không tường nào → không khung; khung quá `MAX_SIDE_MM` (đầu vào lạ) → không khung, không cấp mảng khổng lồ."""
    empty = SpatialLayer(walls=(), openings=(), rooms=(), furniture=())
    assert frame(empty, empty) is None
    far = SpatialLayer(walls=(wall(LOW, 1, (0, 0), (MAX_SIDE_MM, 0)),), openings=(), rooms=(), furniture=())
    assert frame(far) is None


def test_observe_draws_walls_bubbles_and_stairs_in_frame_pixels() -> None:
    """Tường vẽ đúng bề dày; mỗi trục có nhãn cho hai bong bóng ở hai đầu; ô thang là phòng `stairwell` (px khung)."""
    layer, axes = house(LOW)
    box = frame(layer)
    assert box is not None
    obs = observe(layer, axes, box)
    assert (obs.mm_per_px, obs.mask_scale, obs.col_mask) == (MM_PER_PX, 1.0, None)
    assert obs.wall_mask is not None
    assert obs.wall_mask.shape == (box.height_px, box.width_px)
    col, row = round((4700 - box.x0) / MM_PER_PX), round((4500 - box.y0) / MM_PER_PX)
    assert obs.wall_mask[row, col] == 255
    assert obs.wall_mask[row, col + 6] == 0  # tường chịu lực dày 200 mm = 8 px
    assert obs.wall_mask[row, col - 3 : col + 4].min() == 255
    assert len(obs.bubbles) == 2 * len(axes)
    first = obs.bubbles[0]
    assert (first.label, first.x, first.y) == ("A", (0 - box.x0) / MM_PER_PX, (-1500 - box.y0) / MM_PER_PX)
    (stair,) = obs.stairs
    assert (stair.x0, stair.y1) == ((4700 - box.x0) / MM_PER_PX, (3000 - box.y0) / MM_PER_PX)
    assert int(np.count_nonzero(obs.wall_mask)) > 3000


@pytest.mark.parametrize("with_axes", [True, False])
def test_stack_floors_recovers_a_known_shift(with_axes: bool) -> None:
    """Tầng trên = tầng dưới dời (-1200, +800) → độ dời (1200, -800) ± 50 mm từ lớp tường; có lưới thì lưới xác nhận."""
    lower = house(LOW, with_axes=with_axes)
    upper = house(UP, dx=-1200, dy=800, suffix="U", with_axes=with_axes)
    result = stack_floors(lower, upper)
    assert result.shift_mm is not None
    assert result.basis == "mask"
    assert abs(result.shift_mm[0] - 1200) <= 50
    assert abs(result.shift_mm[1] + 800) <= 50
    assert result.conflict == ()
    if with_axes:
        assert "grid" in result.confirmed_by
        assert result.confidence >= 0.9
    else:
        assert result.confidence >= 0.7


def test_stack_floors_has_no_answer_for_an_empty_floor_or_an_oversized_frame() -> None:
    """Tầng không tường hay khung quá lớn → không trả lời (độ dời `None`, độ tin 0)."""
    lower = house(LOW)
    empty = (SpatialLayer(walls=(), openings=(), rooms=(), furniture=()), ())
    assert stack_floors(lower, empty).shift_mm is None
    far, axes = house(UP, dx=MAX_SIDE_MM, suffix="U")
    result = stack_floors(lower, (far, axes))
    assert (result.shift_mm, result.confidence) == (None, 0.0)
