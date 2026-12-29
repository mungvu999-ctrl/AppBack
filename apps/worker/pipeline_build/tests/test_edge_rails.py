"""Lan can nét mảnh ở mép ngoài tầng trên (`edge_rails`, KHUNG-02): đọc được; cặp nét mảnh không phải lan can thì bỏ."""

from decimal import Decimal
from typing import Final

import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.edge_rails import edge_rails
from apps.worker.pipeline_build.lost_walls import wall_mask
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.tests.helpers import build_wrapped
from packages.ml_contracts.artifacts import BoxPx, PointPx, TextPx, WallPx
from packages.testing.fixtures.clock import FakeClock

MM: Final = 12.7


def _wall(x0: float, y0: float, x1: float, y1: float, thick: float = 17) -> WallPx:
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=thick, confidence=1.0)


HOUSE: Final = (
    _wall(100, 100, 700, 100),
    _wall(100, 100, 100, 600),
    _wall(700, 100, 700, 600),
    _wall(100, 500, 700, 500),
)
"""Nhà 7,6 x 5 m; hai tường bên chạy quá tường trước 1,27 m, giữa chúng là ban công."""


def _rail(ink: NDArray[np.bool_], y: int, x0: int, x1: int, thick: int = 9) -> None:
    ink[y, x0:x1] = ink[y + thick - 1, x0:x1] = True


@pytest.mark.parametrize("vertical", [False, True], ids=["ngang", "doc"])
def test_thin_rail_between_two_side_walls_is_read(vertical: bool) -> None:
    """Cặp nét 1 px, phía ngoài trống, hai đầu chạm tường bên → một tường 114 mm."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 595, 110, 690)
    walls: tuple[WallPx, ...] = HOUSE
    if vertical:
        ink = np.ascontiguousarray(ink.T)
        walls = tuple(_wall(w.start.y, w.start.x, w.end.y, w.end.x) for w in HOUSE)
    (rail,) = edge_rails(ink, walls, MM)
    ends = (rail.start.x, rail.start.y, rail.end.x, rail.end.y)
    assert ends == pytest.approx((599.5, 110, 599.5, 690) if vertical else (110, 599.5, 690, 599.5), abs=4)
    assert rail.thickness_px == 9


@pytest.mark.parametrize(
    ("words", "read"),
    [(["BAN CÔNG"], True), (["LÔ GIA 2"], True), (["HIÊN"], False), (["BAN CÔNG", "±0.000"], False)],
)
def test_flat_filed_as_the_ground_storey_keeps_its_balcony_rail(
    fake_clock: FakeClock, words: list[str], read: bool
) -> None:
    """Căn hộ nạp vào "Tầng trệt": bản vẽ ghi ban công thì sàn ở trên cao, vẫn đọc lan can; cốt ±0.000 thì không."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 595, 110, 690)
    mask = wall_mask(ink.shape, HOUSE)
    built = build_wrapped(
        walls=HOUSE,
        texts=[
            TextPx(text=word, box=BoxPx(x_min=300, y_min=530 + 30 * k, x_max=400, y_max=550 + 30 * k), confidence=0.9)
            for k, word in enumerate(words)
        ],
        width_px=900,
        height_px=900,
        fallback_mm_per_px=Decimal(str(MM)),
        clock=fake_clock,
        page=PageRaster(gray=np.where(ink | mask, 0, 255).astype(np.uint8), walls=mask),
        ground_storey=True,
    )
    fronts = [w for w in built.layer.walls if min(w.centreline.start.y, w.centreline.end.y) > 580 * MM]
    assert bool(fronts) is read


def test_rails_may_hold_each_other_up() -> None:
    """Ban công chìa ra: mặt trước chỉ tựa vào hai lan can hông, hai lan can hông tựa vào nhà."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 640, 250, 520)
    for x in (250, 511):
        _rail(ink.T, x, 510, 649)
    house = (*HOUSE[:1], _wall(100, 100, 100, 500), _wall(700, 100, 700, 500), HOUSE[3])
    assert len(edge_rails(ink, house, MM)) == 3
    ink.T[511:520, 510:700] = False
    assert edge_rails(ink, house, MM) == []


def test_small_projecting_balcony_with_an_overrunning_front_is_read() -> None:
    """Ban công nhỏ (bộ chung cư thực tế tt075): hông dày 76 mm dài 0,9 m, mặt trước vượt hông 0,35 m."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 580, 222, 450)
    for x in (250, 445):
        _rail(ink.T, x, 510, 589, 6)
    house = (*HOUSE[:1], _wall(100, 100, 100, 500), _wall(700, 100, 700, 500), HOUSE[3])
    assert len(edge_rails(ink, house, MM)) == 3


def test_sliding_door_leaves_in_an_outer_wall_are_not_rails() -> None:
    """Hai cánh lùa so le trong khe tường mặt ngoài (bộ thực tế tt013, tt060): thành tường thì chắn mất cửa."""
    ink = np.zeros((900, 900), np.bool_)
    walls = (*HOUSE[:1], _wall(100, 100, 100, 500), _wall(700, 100, 700, 500), _wall(100, 500, 300, 500),
             _wall(500, 500, 700, 500))  # fmt: skip
    _rail(ink, 492, 312, 410, 6)
    assert len(edge_rails(ink, walls, MM)) == 0  # một cánh: chỉ tựa một đầu
    _rail(ink, 500, 385, 488, 6)
    assert edge_rails(ink, walls, MM) == []


def test_worktop_facing_a_glazed_front_is_not_a_rail() -> None:
    """Mép bàn bếp giữa hai tường bên, phía kia chỉ còn vách kính (tt093): hộp ô mở nói đó là trong nhà."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 595, 110, 690)
    glazing = BoxPx(x_min=105, y_min=780, x_max=695, y_max=795)
    assert edge_rails(ink, HOUSE, MM, [glazing]) == []
    misread = BoxPx(x_min=105, y_min=585, x_max=695, y_max=610)
    assert len(edge_rails(ink, HOUSE, MM, [misread])) == 1  # mô hình đọc chính lan can thành cửa sổ


@pytest.mark.parametrize(
    ("rails", "why"),
    [
        (((300, 110, 690, 9),), "giữa nhà, hai phía đều có tường"),
        (((595, 250, 500, 9),), "hai đầu không tựa vào đâu"),
        (((595, 110, 150, 9),), "ngắn hơn 0,6 m"),
        (((595, 110, 690, 4),), "mỏng hơn 60 mm: kính"),
        (((595, 110, 690, 25),), "dày hơn 250 mm: bậc tam cấp"),
        (((595, 110, 690, 9), (607, 110, 690, 9)), "nhiều nét song song sát nhau: khung kính, bậc"),
        (((525, 250, 500, 9),), "chạy sát dọc mặt ngoài tường: gạch chân chữ"),
        (((880, 110, 690, 9),), "ngoài khung nhà: thước tỉ lệ"),
    ],
)
def test_pairs_that_are_not_edge_rails(rails: tuple[tuple[int, int, int, int], ...], why: str) -> None:
    ink = np.zeros((900, 900), np.bool_)
    for y, x0, x1, thick in rails:
        _rail(ink, y, x0, x1, thick)
    assert edge_rails(ink, HOUSE, MM) == [], why


def test_pages_without_a_long_wall_give_nothing() -> None:
    """Không tường nào đủ dài để làm khung nhà → không đoán."""
    ink = np.zeros((900, 900), np.bool_)
    _rail(ink, 595, 110, 690)
    assert edge_rails(ink, (_wall(100, 100, 180, 100),), MM) == []
