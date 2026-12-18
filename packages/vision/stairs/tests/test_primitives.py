"""Hàm nền của bộ dò thang: kiểm biên đầu vào (fail-closed), góc hướng, gộp nhóm, gộp cặp theo thứ tự nhân."""

import math

import numpy as np
import pytest

from packages.vision.stairs.primitives import (
    angle_gap,
    as_gray,
    bin_index,
    check_scale,
    groups,
    join_pieces,
    lsd,
    merge_pairs,
    tread_kind,
)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_check_scale__rejects_non_positive_or_non_finite(bad: float) -> None:
    """Thước 0, âm, NaN, vô cực → ValueError: mọi ngưỡng mm đổi ra px sẽ vô nghĩa."""
    with pytest.raises(ValueError, match="mm_per_px"):
        check_scale(bad)


def test_check_scale__accepts_positive() -> None:
    """Thước dương hữu hạn đi qua không lỗi."""
    check_scale(8.4667)


@pytest.mark.parametrize(
    "image",
    [np.zeros((10, 10), np.float32), np.zeros((2, 10, 10, 3), np.uint8), np.zeros(10, np.uint8)],
)
def test_as_gray__rejects_wrong_dtype_or_rank(image: np.ndarray) -> None:
    """LSD chỉ nhận 8 bit một kênh: float, 1D, 4D bị từ chối ngay thay vì lỗi sâu trong OpenCV."""
    with pytest.raises(ValueError, match="uint8"):
        as_gray(image)


def test_as_gray__converts_bgr_and_keeps_gray() -> None:
    """BGR → xám đúng kích thước; ảnh xám trả nguyên đối tượng."""
    gray = np.full((6, 9), 200, np.uint8)
    assert as_gray(gray) is gray
    bgr = np.full((6, 9, 3), 200, np.uint8)
    out = as_gray(bgr)
    assert out.shape == (6, 9)
    assert out.dtype == np.uint8


def test_lsd__blank_page_has_no_segments() -> None:
    """Trang trắng: (0, 4), không None (OpenCV 5.0/5.1 trả khác nhau)."""
    assert lsd(np.full((50, 50), 255, np.uint8)).shape == (0, 4)


def test_angle_gap__wraps_at_180() -> None:
    """1° và 179° lệch 2°; 0° và 90° lệch 90° (lớn nhất)."""
    assert float(angle_gap(1.0, 179.0)) == pytest.approx(2.0)
    assert float(angle_gap(0.0, 90.0)) == pytest.approx(90.0)


def test_bin_index__every_angle_in_exactly_one_cell() -> None:
    """Lưới 4,5°: 0° và 90° là tâm ô (ô 0, ô 20); 179° quấn về ô 0; biên 2,25° vào đúng một ô (NO-868)."""
    theta = np.array([0.0, 89.5, 90.0, 90.5, 179.0, 2.25, 2.26, 177.7])
    assert bin_index(theta, 4.5).tolist() == [0, 20, 20, 20, 0, 0, 1, 39]
    assert bin_index(np.array([1.5, 88.5, 90.0]), 3.0).tolist() == [0, 30, 30]


def test_join_pieces__joins_gap_and_keeps_separate_offsets() -> None:
    """Hai mảnh cùng offset cách khe nhỏ thành một nét (offset trung bình theo độ dài); offset xa giữ riêng."""
    d = np.array([10.0, 11.0, 50.0])
    t0 = np.array([0.0, 12.0, 0.0])
    t1 = np.array([10.0, 22.0, 10.0])
    out = join_pieces(d, t0, t1, tol=3.0, gap=5.0)
    assert out.shape == (2, 3)
    joined = out[np.argmin(out[:, 0])]
    assert joined[1] == 0.0
    assert joined[2] == 22.0
    assert joined[0] == pytest.approx(10.5)


def test_groups__drops_small_components_and_orders_by_first_index() -> None:
    """Thành phần nhỏ hơn `min_size` bị bỏ; nhóm sắp theo chỉ số nhỏ nhất."""
    assert groups(6, [(4, 5), (5, 3), (0, 1)], 2) == [[0, 1], [3, 4, 5]]
    assert groups(6, [(4, 5), (5, 3), (0, 1)], 3) == [[3, 4, 5]]
    assert groups(0, [], 1) == []


def test_merge_pairs__restarts_after_each_merge() -> None:
    """Gộp cặp đầu tiên rồi duyệt lại từ đầu: [0,2] + [3,5] rồi mới tới [6,8]; phần tử gộp nằm ở chỗ phần tử đầu."""

    def near(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return max(a[0], b[0]) - min(a[1], b[1]) <= 1

    def join(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
        return min(a[0], b[0]), max(a[1], b[1])

    assert merge_pairs([(0, 2), (6, 8), (3, 5), (20, 21)], near, join) == [(0, 8), (20, 21)]
    assert merge_pairs([], near, join) == []


@pytest.mark.parametrize(("n", "kind"), [(3, "steps"), (4, "steps"), (5, "stair"), (18, "stair")])
def test_tread_kind__five_treads_is_stair(n: int, kind: str) -> None:
    """Biên 4/5 bậc của "steps"/"stair"."""
    assert tread_kind(n) == kind


def _old_join_pieces(d: np.ndarray, t0: np.ndarray, t1: np.ndarray, tol: float, gap: float) -> np.ndarray:
    """Bản tham chiếu: `join_pieces` vòng Python **trước** khi vector hoá (ec6d40d6), chép nguyên văn."""
    keep: list[list[float]] = []
    for i in np.argsort(t0):
        for k in keep:
            if abs(d[i] - k[0]) < tol and t0[i] - k[2] <= gap:
                w0, w1 = k[2] - k[1], t1[i] - t0[i]
                k[0] = (k[0] * w0 + d[i] * w1) / (w0 + w1)
                k[2] = max(k[2], float(t1[i]))
                break
        else:
            keep.append([float(d[i]), float(t0[i]), float(t1[i])])
    return np.array(keep, dtype=np.float64).reshape(-1, 3)


def _same_bits(new: np.ndarray, old: np.ndarray) -> bool:
    """Bằng nhau từng bit (cả NaN, cả dấu của 0), cùng dạng, cùng kiểu."""
    return new.shape == old.shape and new.dtype == old.dtype and new.tobytes() == old.tobytes()


def test_join_pieces__bit_identical_to_python_loop_randomized() -> None:
    """1.500 họ ngẫu nhiên (offset lượng tử hoá để nhiều nét cùng khớp, t0 trùng để thử thứ tự `argsort`, mảnh dài 0,
    khe đúng bằng `gap`, lệch đúng bằng `tol`): kết quả trùng từng bit với vòng Python cũ."""
    rng = np.random.default_rng(20261218)
    for trial in range(1500):
        n = int(rng.choice([0, 1, 2, 3, 5, 17, 60, 200]))
        step = float(rng.choice([0.5, 1.0, 3.0]))
        d = np.round(rng.uniform(0, 40, n) / step) * step
        t0 = np.round(rng.uniform(0, 500, n), int(rng.integers(0, 3)))
        t1 = t0 + np.round(rng.choice([0.0, 0.25, 5.0, 40.0, 120.0], n) * rng.uniform(0, 1, n), 1)
        tol, gap = float(rng.choice([3.0, step, 2.5])), float(rng.choice([0.0, 5.0, 14.17, 120.0]))
        with np.errstate(invalid="ignore", divide="ignore"):  # mảnh dài 0 nối mảnh dài 0: 0/0 ở cả hai bản
            new, old = join_pieces(d, t0, t1, tol, gap), _old_join_pieces(d, t0, t1, tol, gap)
        assert _same_bits(new, old), trial


def test_join_pieces__bit_identical_on_edge_inputs() -> None:
    """Rỗng, một mảnh, NaN/vô cực trong offset và đầu mút, số rất lớn: trùng từng bit với vòng cũ."""
    cases = [
        ([], [], []),
        ([1.0], [2.0], [3.0]),
        ([np.nan, 1.0, 1.0], [0.0, 1.0, 2.0], [1.0, 2.0, np.nan]),
        ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
        ([1.0, 1.0, 1.0], [0.0, 5.0, np.inf], [5.0, np.inf, np.inf]),
        ([1e12, 1e12 + 1, -1e12], [0.0, 1e9, 1e9], [1e9, 2e9, 3e9]),
        ([-0.0, 0.0, 2.9999999], [0.0, 10.0, 15.0], [10.0, 15.0, 20.0]),
    ]
    for d, t0, t1 in cases:
        da, t0a, t1a = (np.array(v, dtype=np.float64) for v in (d, t0, t1))
        with np.errstate(invalid="ignore", divide="ignore"):
            new, old = join_pieces(da, t0a, t1a, 3.0, 5.0), _old_join_pieces(da, t0a, t1a, 3.0, 5.0)
        assert _same_bits(new, old), (d, t0, t1)
