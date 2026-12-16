"""Làm sạch vòng và tam giác hoá nắp (GLB `blocked` vì điểm vòng thẳng hàng, e2e H-02 07/11)."""

from typing import Any

import pytest
import shapely
from shapely.geometry import GeometryCollection, Polygon

from packages.domain.model_export import units
from packages.domain.model_export.units import cap_triangles, clean_ring, polygon_rings

U_SHAPE = [[0.0, 0.0], [3.0, 0.0], [3.0, 2.0], [2.0, 2.0], [2.0, 1.0], [1.0, 1.0], [1.0, 2.0], [0.0, 2.0]]
"""(3,2), (2,2), (1,2), (0,2) thẳng hàng mà không liền nhau (ca sàn)."""


def _area(verts: list[list[float]], t: list[int]) -> float:
    """Diện tích có dấu của tam giác."""
    a, b, c = (verts[i] for i in t)
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2


def _check(rings: list[list[list[float]]]) -> list[list[int]]:
    """Nắp CCW, không suy biến, tổng bằng diện tích đa giác."""
    caps = cap_triangles(rings)
    verts = [v for r in rings for v in r]
    assert all(_area(verts, t) >= 1e-10 for t in caps)
    assert sum(_area(verts, t) for t in caps) == pytest.approx(Polygon(rings[0], rings[1:]).area, abs=1e-8)
    return caps


def test_clean_ring__duplicates_collinear_spike() -> None:
    """Điểm trùng, thẳng hàng và gai quay ngược bị bỏ; góc giữ lại."""
    ring = [[0.0, 0.0], [0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [2.0, 1.0], [2.0, 1.5], [2.0, 1.2], [2.0, 2.0], [0.0, 2.0]]
    assert clean_ring(ring) == [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
    assert len(clean_ring([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])) < 3


def test_polygon_rings__cleaned_and_collapsed() -> None:
    """Nút nối bị bỏ; lỗ suy biến bị loại."""
    poly = Polygon([(0, 0), (1, 0), (2, 0), (2, 2), (0, 2)])
    assert polygon_rings(poly) == [[[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]]
    tiny_hole = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)], [[(1, 1), (1.00001, 1), (1, 1.00001)]])
    assert len(polygon_rings(tiny_hole)) == 1


def test_polygon_rings__collapsed_outer_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vòng ngoài co còn dưới 3 điểm → lỗi rõ ràng."""
    monkeypatch.setattr(units, "clean_ring", lambda pts: pts[:2])
    with pytest.raises(ValueError, match="vòng ngoài suy biến"):
        polygon_rings(Polygon([(0, 0), (1, 0), (1, 1)]))


def test_cap_triangles__non_adjacent_collinear_and_hole() -> None:
    """Hình chữ U có đỉnh thẳng hàng không liền nhau; hình vuông có lỗ."""
    assert len(_check([U_SHAPE])) == 6
    holed = polygon_rings(Polygon([(0, 0), (4, 0), (4, 4), (0, 4)], [[(1, 1), (2, 1), (2, 2), (1, 2)]]))
    assert len(_check(holed)) == 8


def _fake(tris: Any) -> Any:
    """Thay cho `shapely.constrained_delaunay_triangles`."""
    return lambda _poly: GeometryCollection([Polygon(t) for t in tris])


SQUARE = [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]


@pytest.mark.parametrize(
    ("tris", "msg"),
    [
        ([[(0, 0), (2, 0), (1, 1)]], "không thuộc vòng"),
        ([[(0, 0), (2, 0), (2, 2)]], "diện tích nắp"),
        ([[(0, 0), (2, 0), (2, 2)], [(0, 0), (2, 0), (0, 2)]], "cạnh vòng"),
    ],
)
def test_cap_triangles__checks(
    monkeypatch: pytest.MonkeyPatch, tris: list[list[tuple[float, float]]], msg: str
) -> None:
    """Đỉnh lạ, lệch diện tích, cạnh vòng không thuộc đúng một tam giác → `ValueError`."""
    monkeypatch.setattr(shapely, "constrained_delaunay_triangles", _fake(tris))
    with pytest.raises(ValueError, match=msg):
        cap_triangles([SQUARE])


def test_cap_triangles__drops_zero_area_and_orients(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tam giác diện tích 0 bị bỏ; tam giác cùng chiều kim đồng hồ bị đảo."""
    tris = [[(0, 0), (2, 2), (2, 0)], [(0, 0), (2, 2), (0, 2)], [(0, 0), (2, 0), (2, 0)]]
    monkeypatch.setattr(shapely, "constrained_delaunay_triangles", _fake(tris))
    assert cap_triangles([SQUARE]) == [[0, 1, 2], [0, 2, 3]]
