"""Nắp của mọi đa giác chân tường/sàn trên hai bản vẽ thật (bench-3d r5): không điểm vòng thẳng hàng, nắp hợp lệ."""

import json
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from packages.domain.model_export import units
from packages.domain.model_export.plan.slabs import slab_plan
from packages.domain.model_export.plan.walls import wall_plan
from packages.domain.model_export.records import RecordBook
from packages.domain.model_export.units import cap_triangles, polygon_rings, polygons_of

DATA = Path(__file__).parent / "data"


def _area(verts: list[list[float]], t: list[int]) -> float:
    """Diện tích có dấu của tam giác."""
    a, b, c = (verts[i] for i in t)
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2


@pytest.mark.parametrize("name", ["ch-08", "nt-02"])
def test_caps__bench_fixtures(name: str) -> None:
    """Mọi đa giác tường/sàn kết cấu/sàn hoàn thiện của bản vẽ thật: vòng sạch, nắp CCW đủ diện tích."""
    data = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    height = data["heightMm"] / 1000
    book = RecordBook()
    wp = wall_plan(data["walls"], data["levelId"], height, book)
    sl = slab_plan(data["rooms"], wp.union, data["levelId"], height, book, [])
    geoms = [p["own"] for p in wp.pieces] + [sl.structural] + [f["geom"] for f in sl.finishes]
    count = 0
    for poly in (p for g in geoms for p in polygons_of(g)):
        rings = polygon_rings(poly)
        for ring in rings:
            n = len(ring)
            assert all(
                abs(units._cross(ring[i - 1], ring[i], ring[(i + 1) % n])) >= units.COLLINEAR_EPS for i in range(n)
            )
        caps = cap_triangles(rings)
        verts = [v for r in rings for v in r]
        assert all(_area(verts, t) >= units.AREA_EPS for t in caps)
        assert sum(_area(verts, t) for t in caps) == pytest.approx(Polygon(rings[0], rings[1:]).area, abs=1e-8)
        count += 1
    assert count > 10
