"""Bộ chuyển lớp tầng (mm) → `FloorObservation` và chồng hai tầng từ lớp của pipeline (NHA-11a, nợ NO-522).

Dữ liệu tổng hợp: căn nhà mẫu của `packages/testing/factories/stacking.py`, tầng trên là bản dời của tầng dưới, nên
đáp án đúng biết trước. Chưa đo trên tầng thật ở đây (xem `changes/NHA-11a.md`).
"""

from dataclasses import replace

import numpy as np
import pytest
from numpy.typing import NDArray

from packages.domain.spatial.model import SpatialLayer
from packages.testing.factories.stacking import XY, house, shifted, wall
from packages.vision.stacking import floors
from packages.vision.stacking.floors import MAX_SIDE_MM, MM_PER_PX, Frame, fine_shift, frame, observe, stack_floors
from packages.vision.stacking.pair import stack_pair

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


def test_stack_floors_refines_below_the_check_grid() -> None:
    """Độ dời lẻ (13, 338), tường theo cả hai hướng → trong 5 mm ở cả hai trục; mọi trường khác giữ như `stack_pair`."""
    lower = house(LOW)
    upper = house(UP, dx=-13, dy=-338, suffix="U")
    result = stack_floors(lower, upper)
    assert result.shift_mm is not None
    assert abs(result.shift_mm[0] - 13) <= 5
    assert abs(result.shift_mm[1] - 338) <= 5
    box = frame(lower[0], upper[0])
    assert box is not None
    raw = stack_pair(observe(*lower, box), observe(*upper, box))
    assert raw.shift_mm is not None
    assert replace(result, shift_mm=raw.shift_mm) == raw


def test_fine_shift_keeps_the_grid_answer_without_enough_matched_wall() -> None:
    """Chỉ 1 m tường khớp (< `FINE_MIN_POINTS` điểm trong 150 mm) → giữ đáp án lưới dù dời 15 mm khớp hơn; 7 m: dời."""
    lower, _ = house(LOW)
    stub = SpatialLayer(walls=(wall(UP, 1, (-15, 1000), (-15, 2000)),), openings=(), rooms=(), furniture=())
    assert fine_shift(lower, stub, (0, 0)) == (0, 0)
    longer = SpatialLayer(walls=(wall(UP, 1, (-15, 1000), (-15, 8000)),), openings=(), rooms=(), furniture=())
    assert fine_shift(lower, longer, (0, 0)) == (15, 0)


def test_fine_shift_thins_samples_on_a_floor_with_many_walls(monkeypatch: pytest.MonkeyPatch) -> None:
    """300 tường: số cặp điểm - đoạn mỗi ứng viên không quá trần, đáp án vẫn đúng độ dời thật."""
    segments = [((x, y), (x + 1500, y + 900 * (x % 2))) for x in range(0, 30000, 2001) for y in range(0, 40000, 2000)]
    lower, upper = _layer(LOW, segments, 0, 0), _layer(UP, segments, -15, 10)
    pairs: list[int] = []
    real = floors._nearest

    def counted(points: NDArray[np.float64], segs: NDArray[np.float64]) -> NDArray[np.float64]:
        """Đếm số cặp của mỗi lượt chấm."""
        pairs.append(len(points) * len(segs))
        return real(points, segs)

    monkeypatch.setattr(floors, "_nearest", counted)
    assert fine_shift(lower, upper, (0, 0)) == (15, -10)
    assert max(pairs) <= floors.FINE_MAX_PAIRS


def _layer(level_id: str, segments: list[tuple[XY, XY]], dx: int, dy: int) -> SpatialLayer:
    """Lớp chỉ có tường theo `segments`, dời (dx, dy) mm."""
    walls = tuple(wall(level_id, i, shifted(a, dx, dy), shifted(b, dx, dy)) for i, (a, b) in enumerate(segments))
    return SpatialLayer(walls=walls, openings=(), rooms=(), furniture=())


def test_fine_shift_keeps_the_grid_answer_on_an_axis_with_few_walls() -> None:
    """Sáu tường ngang dài, hai tường đứng ngắn: y được mài từ đáp án gốc lẻ (3, -7); x ít tường làm chứng nên giữ."""
    rows = [((0, y), (10000, y)) for y in range(0, 6000, 1000)]
    segments = [*rows, ((3000, 0), (3000, 1000)), ((7000, 2000), (7000, 3000))]
    lower, upper = _layer(LOW, segments, 0, 0), _layer(UP, segments, -18, 12)
    assert fine_shift(lower, upper, (3, -7)) == (3, -12)


def test_fine_shift_does_not_drift_when_the_floors_have_different_walls() -> None:
    """Tường đứng lệch hai phía (đổi bố trí phòng), chỉ một đoạn ngắn kéo x 20 mm: x giữ đáp án lưới, y vẫn mài đúng."""
    rows = [((0, y), (9000, y)) for y in range(0, 4001, 2000)]
    below = [*rows, *(((x, 0), (x, 4000)) for x in (0, 3000, 6000, 9000)), ((12000, 0), (12000, 500))]
    above = [*rows, *(((x, 0), (x, 4000)) for x in (100, 2900, 6100, 8900)), ((12020, 0), (12020, 500))]
    lower, upper = _layer(LOW, below, 0, 0), _layer(UP, above, 0, 10)
    assert fine_shift(lower, upper, (0, 0)) == (0, -10)
