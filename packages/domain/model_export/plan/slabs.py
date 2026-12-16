"""Sàn kết cấu, sàn hoàn thiện và trần 2D của một tầng.

Mọi phép boolean ở 2D (shapely, lưới `GRID`); Blender chỉ đùn. Không dùng boolean 3D cho sàn/trần.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from packages.domain.model_export.defaults import MIN_ROOM_AREA_M2, ceiling_height_m
from packages.domain.model_export.records import RecordBook
from packages.domain.model_export.units import GRID, solid, to_m


@dataclass(frozen=True)
class SlabPlan:
    """`structural` = hợp của phòng và chân tường, **chưa** trừ lỗ sàn (người gọi trừ `floor_holes`); `finishes`/
    `ceilings` theo phòng, sắp theo `roomId`; `ceilings` chưa trừ lỗ trần (người gọi trừ `own_ceiling_holes`)."""

    structural: BaseGeometry
    finishes: list[dict[str, Any]]
    ceilings: list[dict[str, Any]]


def _room_polygon(room: dict[str, Any], level_id: str, book: RecordBook) -> BaseGeometry | None:
    """Đường bao phòng → đa giác mét hợp lệ, hoặc `None` (đã ghi sổ `skipped major`)."""
    outline = room.get("outline") or []
    if len(outline) < 3:
        book.add(level_id, "room", room["id"], "skipped", "major", "đường bao phòng ít hơn 3 điểm")
        return None
    poly: BaseGeometry = Polygon([to_m(p) for p in outline])
    if not poly.is_valid:
        poly = shapely.make_valid(poly)
        book.add(level_id, "room", room["id"], "degraded", "minor", "đường bao phòng tự cắt, đã sửa hình")
    poly = solid(shapely.set_precision(poly, GRID))
    if poly.area < MIN_ROOM_AREA_M2:
        book.add(level_id, "room", room["id"], "skipped", "major", "phòng nhỏ hơn 0,2 m²")
        return None
    return poly


def slab_plan(
    rooms: list[dict[str, Any]],
    wall_union: BaseGeometry,
    level_id: str,
    height_m: float,
    book: RecordBook,
    floor_holes: Sequence[BaseGeometry],
) -> SlabPlan:
    """Sàn kết cấu = hợp phòng và chân tường; trần mỗi phòng = phòng - chân tường; hoàn thiện = trần - `floor_holes`.

    `floor_holes` là lỗ **sàn** tầng này (cầu thang tầng dưới đi lên); không khoét trần, không khoét `structural` —
    người gọi tự trừ chúng khỏi `structural`, và trừ lỗ trần (`StairPlan.own_ceiling_holes`) khỏi `ceilings`.
    Trần ở `z = min(2,7, H - 0,25)` m. Phòng bị chân tường phủ hết → `degraded major`, không sàn/trần; sàn nằm trọn
    trong lỗ → `degraded minor`, chỉ có trần. Kết quả không phụ thuộc thứ tự `rooms`.
    """
    holes = shapely.union_all(floor_holes, grid_size=GRID)
    polys: list[BaseGeometry] = [wall_union]
    finishes: list[dict[str, Any]] = []
    ceilings: list[dict[str, Any]] = []
    z = ceiling_height_m(height_m)
    for room in sorted(rooms, key=lambda r: str(r["id"])):
        poly = _room_polygon(room, level_id, book)
        if poly is None:
            continue
        polys.append(poly)
        inner = solid(shapely.difference(poly, wall_union, grid_size=GRID))
        if inner.is_empty:
            book.add(level_id, "room", room["id"], "degraded", "major", "phòng bị chân tường phủ hết")
            continue
        ceilings.append({"roomId": room["id"], "geom": inner, "z": z})
        finish = solid(shapely.difference(inner, holes, grid_size=GRID))
        if finish.is_empty:
            book.add(level_id, "room", room["id"], "degraded", "minor", "sàn phòng nằm trọn trong lỗ cầu thang")
            continue
        finishes.append({"roomId": room["id"], "geom": finish})
    structural = solid(shapely.union_all(polys, grid_size=GRID))
    return SlabPlan(structural=structural, finishes=finishes, ceilings=ceilings)
