"""Đổi đơn vị/trục và hình học vòng: mm của editor (Y hướng xuống) → mét của bản xuất (Y hướng lên).

Mọi toạ độ xuất được làm tròn về lưới `GRID` (0,1 mm) để kế hoạch tất định giữa các lần dựng. `cap_triangles` tự
kiểm kết quả tam giác hoá (đỉnh, diện tích, cạnh vòng) và ném `ValueError` thay vì để Blender nhận nắp hỏng.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any, Final

import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

from packages.domain.model_export.defaults import SLIVER_AREA_M2

GRID: Final = 1e-4
"""Lưới làm tròn toạ độ xuất (mét)."""
COLLINEAR_EPS: Final = 1e-10
"""|tích chéo| (m²) dưới ngưỡng này thì ba điểm vòng coi là thẳng hàng. Trên lưới 0,1 mm mọi tích chéo khác 0 đều
≥ 1e-8 m² (một ô lưới), nên ngưỡng chỉ bắt đúng điểm thẳng hàng tuyệt đối hay điểm trùng."""
AREA_EPS: Final = 1e-10
"""Tam giác nắp nhỏ hơn ngưỡng (m²) bị bỏ; tổng nắp vẫn phải bằng diện tích đa giác ±1e-8."""


def to_m(point_mm: Mapping[str, int]) -> tuple[float, float]:
    """Điểm `{x, y}` mm của editor → `(X, Y)` mét, lật trục Y (editor Y xuống, bản xuất Y lên)."""
    return (point_mm["x"] / 1000, -point_mm["y"] / 1000)


def polygons_of(geom: Any) -> list[Polygon]:
    """Các `Polygon` không rỗng trong một hình shapely bất kỳ (rỗng/`None` → `[]`); đường, điểm bị bỏ."""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


def room_polygons(rooms: list[dict[str, Any]]) -> list[Polygon]:
    """Đa giác mét của các phòng có đường bao ≥ 3 điểm (dùng để dò phía phòng); phòng suy biến bị bỏ qua."""
    return [Polygon([to_m(p) for p in r["outline"]]) for r in rooms if len(r.get("outline") or ()) >= 3]


def solid(geom: BaseGeometry) -> BaseGeometry:
    """Chỉ giữ các mảnh đa giác ≥ `SLIVER_AREA_M2` (bỏ đường/điểm/mảnh vụn sau phép boolean); một mảnh → `Polygon`,
    còn lại → `MultiPolygon` (rỗng khi không còn mảnh nào)."""
    parts = [p for p in polygons_of(geom) if p.area >= SLIVER_AREA_M2]
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def rounded(*xs: float) -> list[float]:
    """Làm tròn 6 chữ số (µm) để `plan.json` tất định giữa các lần dựng."""
    return [round(x, 6) for x in xs]


def _cross(a: list[float], b: list[float], c: list[float]) -> float:
    """Thành phần z của (b - a) x (c - b)."""
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])


def clean_ring(pts: list[list[float]]) -> list[list[float]]:
    """Bỏ điểm trùng và điểm thẳng hàng liền kề (kể cả gai quay ngược) tới khi ổn định.

    Điểm thẳng hàng (nút nối tường do `polygonize` sinh) làm Blender lấp tam giác diện tích 0. Quét lại từ đầu sau mỗi
    lần xoá là O(n²): vòng chỉ vài chục điểm; vòng hàng nghìn điểm thì đổi sang quét một lượt có ngăn xếp.
    """
    ring = list(pts)
    changed = True
    while changed and len(ring) >= 3:
        changed = False
        for i in range(len(ring)):
            prev, cur, nxt = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
            if cur == prev or abs(_cross(prev, cur, nxt)) < COLLINEAR_EPS:
                del ring[i]
                changed = True
                break
    return ring


def _ring(coords: Any) -> list[list[float]]:
    """Vòng mở (bỏ điểm khép) đã làm tròn 4 số và đã `clean_ring`."""
    pts = [[round(float(x), 4), round(float(y), 4)] for x, y, *_ in coords]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return clean_ring(pts)


def polygon_rings(geom: Any) -> list[list[list[float]]]:
    """Các vòng của **một** `Polygon`: vòng ngoài CCW trước, rồi lỗ CW; không điểm khép, không điểm trùng/thẳng hàng.

    Lỗ co còn dưới 3 điểm bị bỏ; vòng ngoài co thì `ValueError`. `MultiPolygon` → `ValueError` (người gọi tách bằng
    `polygons_of` trước) thay vì trộn các mảnh vào một vòng.
    """
    if isinstance(geom, MultiPolygon):
        raise ValueError("MultiPolygon: tách bằng polygons_of() trước")
    p = orient(geom, 1.0)
    outer = _ring(p.exterior.coords)
    if len(outer) < 3:
        raise ValueError("vòng ngoài suy biến sau khi bỏ điểm thẳng hàng")
    holes = [r for r in (_ring(h.coords) for h in p.interiors) if len(r) >= 3]
    return [outer, *holes]


def _area(a: list[float], b: list[float], c: list[float]) -> float:
    """Diện tích có dấu của tam giác abc."""
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2


def _triangles(verts: list[list[float]], poly: Polygon) -> list[list[int]]:
    """Tam giác CCW của Delaunay ràng buộc, theo chỉ số đỉnh của các vòng nối liền; bỏ tam giác dưới `AREA_EPS`.

    Đỉnh tam giác không trùng đỉnh vòng nào (shapely chèn điểm) → `ValueError`.
    """
    index: dict[tuple[float, float], int] = {}
    for i, v in enumerate(verts):
        index.setdefault((v[0], v[1]), i)
    tris: list[list[int]] = []
    for tri in shapely.constrained_delaunay_triangles(poly).geoms:
        ids = []
        for x, y in shapely.get_coordinates(tri)[:3]:
            key = (round(x, 4), round(y, 4))
            if key not in index:
                raise ValueError(f"tam giác nắp có đỉnh {key} không thuộc vòng")
            ids.append(index[key])
        area = _area(*(verts[i] for i in ids))
        if abs(area) >= AREA_EPS:
            tris.append(ids if area > 0 else [ids[0], ids[2], ids[1]])
    return tris


def _check_ring_edges(rings: list[list[list[float]]], tris: list[list[int]]) -> None:
    """Mỗi cạnh vòng phải thuộc **đúng một** tam giác nắp (nắp kín, không chồng) — sai → `ValueError`."""
    edges: Counter[tuple[int, ...]] = Counter()
    for a, b, c in tris:
        edges.update(tuple(sorted(e)) for e in ((a, b), (b, c), (c, a)))
    start = 0
    for ring in rings:
        n = len(ring)
        for k in range(n):
            e = tuple(sorted((start + k, start + (k + 1) % n)))
            if edges[e] != 1:
                raise ValueError(f"cạnh vòng {e} thuộc {edges[e]} tam giác nắp")
        start += n


def cap_triangles(rings: list[list[list[float]]]) -> list[list[int]]:
    """Tam giác nắp (mặt trên/dưới) của lăng trụ `rings`, bộ ba chỉ số CCW vào đỉnh các vòng nối liền theo thứ tự.

    Kiểm kết quả trước khi trả: đỉnh phải là đỉnh vòng, tổng diện tích khớp đa giác ±1e-8 m², mỗi cạnh vòng thuộc đúng
    một tam giác. Sai một điều → `ValueError` (người gọi ghi sổ, không để Blender dựng nắp hở).

    Giới hạn đã biết: đa giác hợp lệ có lỗ chạm vòng ngoài (hay hai lỗ chạm nhau) tại một đỉnh cũng ra `ValueError`,
    vì đỉnh trùng toạ độ chỉ giữ chỉ số của vòng đầu nên cạnh của vòng sau "thuộc 0 tam giác". Người gọi (`build`)
    bắt lỗi và ghi sổ; nhận đỉnh theo cặp (vòng, toạ độ) là đường nâng cấp.
    """
    poly = Polygon(rings[0], rings[1:])
    verts = [v for ring in rings for v in ring]
    tris = _triangles(verts, poly)
    total = sum(_area(*(verts[i] for i in t)) for t in tris)
    if abs(total - poly.area) > 1e-8:
        raise ValueError(f"diện tích nắp {total:.8f} khác đa giác {poly.area:.8f}")
    _check_ring_edges(rings, tris)
    return tris
