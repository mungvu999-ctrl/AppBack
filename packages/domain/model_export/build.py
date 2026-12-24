"""Ảnh chụp → plan.json: lắp các kế hoạch `plan/*` thành một kế hoạch dựng. Thuần: không IO, không Blender.

Z của lăng trụ/hộp khoét/assembly/instance tính từ cốt sàn của tầng (mét); Blender cộng `levels[].elevation`. Sàn kết
cấu nằm ở z ∈ [-0,15; 0]. Lỗ cầu thang: `upper_slab_holes` của tầng dưới khoét sàn kết cấu và sàn hoàn thiện tầng
trên (`slab_plan(floor_holes=…)`), `own_ceiling_holes` khoét trần tầng mình — mỗi lỗ trừ đúng một lần, đúng mặt.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

import shapely
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry

from packages.domain.model_export.assets import AssetResolver
from packages.domain.model_export.defaults import FINISH_FLOOR_M, STRUCTURAL_SLAB_M
from packages.domain.model_export.materials import MaterialResolver, Role
from packages.domain.model_export.plan.openings import openings_plan
from packages.domain.model_export.plan.schema import SCHEMA_VERSION
from packages.domain.model_export.plan.slabs import SlabPlan, slab_plan
from packages.domain.model_export.plan.stairs import StairPlan, stairs_plan
from packages.domain.model_export.plan.walls import WallPlan, wall_plan
from packages.domain.model_export.records import RecordBook
from packages.domain.model_export.snapshot import fingerprint, snapshot_sha
from packages.domain.model_export.units import GRID, cap_triangles, polygon_rings, polygons_of, room_polygons, solid

CEILING_T_M: Final = FINISH_FLOOR_M
"""Trần dựng như tấm 20 mm (cùng bề dày sàn hoàn thiện)."""
ROOM_PROBE_M: Final = 0.05
"""Điểm dò phía ngoài cạnh tường bao cách trung điểm cạnh 5 cm: rơi vào phòng thì cạnh đó sơn màu trong."""


_VOID_NAME: Final = re.compile(r"(ô )?(thông tầng|giếng trời)( \d+)?\Z", re.IGNORECASE)
"""Tên ô không có sàn; "sảnh thông tầng" là phòng có khoảng thông bên trên, vẫn có sàn."""


@dataclass(frozen=True)
class _Part:
    """Định danh một nhóm lăng trụ: tên gốc (mảnh sau thêm `_<k>`), tầng, nhóm Blender, loại, id ứng dụng."""

    name: str
    level: str
    group: str
    kind: str
    app_id: str


@dataclass
class _Ctx:
    """Ngữ cảnh dựng dùng chung của cả ảnh chụp: tra vật liệu, tra mẫu, sổ dựng, sân lộ thiên `(tầng, phòng)`,
    ô thông tầng `(tầng, phòng) → (tầng dưới, đa giác)`."""

    mats: MaterialResolver
    assets: AssetResolver
    book: RecordBook
    terraces: frozenset[tuple[str, str]] = frozenset()
    voids: Mapping[tuple[str, str], tuple[str, Polygon]] = field(default_factory=dict)


def _same(key: str) -> dict[str, Any]:
    """Một vật liệu cho mọi mặt của lăng trụ."""
    return {"side": key, "top": key, "bottom": key}


def _prisms(
    geom: BaseGeometry, part: _Part, z: tuple[float, float], faces: dict[str, Any], book: RecordBook
) -> list[dict[str, Any]]:
    """Một lăng trụ mỗi mảnh đa giác của `geom`, nắp là tam giác Delaunay ràng buộc.

    Mảnh không dựng được nắp (`cap_triangles` ném `ValueError`, vd. lỗ chạm vòng ngoài tại một đỉnh — NO-900) bị bỏ và
    ghi `degraded major`; các mảnh khác vẫn dựng.
    """
    out: list[dict[str, Any]] = []
    for k, poly in enumerate(polygons_of(geom)):
        try:
            rings = polygon_rings(poly)
            caps = cap_triangles(rings)
        except ValueError:
            book.add(
                part.level, part.kind, part.app_id, "degraded", "major", f"bỏ mảnh {k}: không dựng được mặt trên/dưới"
            )
            continue
        out.append(
            {
                "name": part.name if k == 0 else f"{part.name}_{k}",
                "level": part.level,
                "group": part.group,
                "kind": part.kind,
                "appId": part.app_id,
                "rings": rings,
                "caps": caps,
                "z0": round(z[0], 4),
                "z1": round(z[1], 4),
                "faceMaterials": {**faces, "sideByRoom": []},
                "props": {"prov_geometry": "document"},
            }
        )
    return out


def _side_by_room(ring: list[list[float]], room_polys: list[Polygon], material: str) -> list[dict[str, Any]]:
    """Các cạnh vòng ngoài có phòng ở phía ngoài (dò cách `ROOM_PROBE_M`) mang `material` (sơn trong)."""
    out: list[dict[str, Any]] = []
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        probe = Point((a[0] + b[0]) / 2 + dy / length * ROOM_PROBE_M, (a[1] + b[1]) / 2 - dx / length * ROOM_PROBE_M)
        if any(p.contains(probe) for p in room_polys):
            out.append({"edgeIndex": i, "ring": 0, "material": material})
    return out


def _wall_prisms(
    wp: WallPlan, walls: list[dict[str, Any]], room_polys: list[Polygon], level: str, ctx: _Ctx
) -> list[dict[str, Any]]:
    """Lăng trụ tường; tường bao mang sơn ngoài, cạnh giáp phòng mang sơn trong; tường ngăn một màu."""
    paints = {w["id"]: w.get("paint") or {} for w in walls}
    out: list[dict[str, Any]] = []
    for piece in wp.pieces:
        wid, envelope = piece["id"], piece["kind"] == "envelope"
        paint = paints.get(wid, {})
        role: Role = "wall_partition" if piece["kind"] == "partition" else "wall_interior"
        inner = ctx.mats.resolve(paint.get("interior"), role, level, wid, ctx.book)
        cap = ctx.mats.resolve(None, "wall_cap", level, wid, ctx.book)
        side = ctx.mats.resolve(paint.get("exterior"), "wall_exterior", level, wid, ctx.book) if envelope else inner
        part = _Part(f"Wall_{wid}", level, "Walls", "wall", wid)
        prisms = _prisms(
            piece["own"], part, (0.0, piece["heightM"]), {"side": side, "top": cap, "bottom": cap}, ctx.book
        )
        for p in prisms if envelope else ():
            p["faceMaterials"]["sideByRoom"] = _side_by_room(p["rings"][0], room_polys, inner)
        if prisms:
            ctx.book.add(level, "wall", wid, "built", "info")
        out.extend(prisms)
    return out


def _fan_cutters(
    cutters: list[dict[str, Any]],
    prisms: list[dict[str, Any]],
    openings: list[dict[str, Any]],
    level: str,
    book: RecordBook,
) -> list[dict[str, Any]]:
    """Tường bị chia nhiều mảnh nhận hộp khoét trên mọi mảnh (`Wall_X`, `Wall_X_1`, …).

    Tường chủ không còn lăng trụ nào (mọi mảnh bị `_prisms` bỏ) → bỏ hộp khoét, ghi ô mở `degraded major`, để
    `validate_plan` không gặp hộp khoét trỏ vào tường không có.
    """
    names = [p["name"] for p in prisms]
    kinds = {o["id"]: o["kind"] for o in openings}
    out: list[dict[str, Any]] = []
    for c in cutters:
        targets = [n for n in names if n == c["target"] or n.startswith(c["target"] + "_")]
        if not targets:
            book.add(level, kinds[c["appId"]], c["appId"], "degraded", "major", "tường chủ không dựng được, bỏ ô mở")
        out.extend({**c, "target": t, "level": level} for t in targets)
    return out


def _minus(geom: BaseGeometry, holes: Sequence[BaseGeometry]) -> BaseGeometry:
    """`geom - holes` trên lưới `GRID`, bỏ mảnh vụn (`solid`); không lỗ → `geom` nguyên."""
    return solid(shapely.difference(geom, shapely.union_all(holes, grid_size=GRID), grid_size=GRID)) if holes else geom


def _stairs(
    visible: list[Mapping[str, Any]], built: set[str], ctx: _Ctx
) -> tuple[dict[str, StairPlan], dict[str, list[Polygon]]]:
    """Kế hoạch cầu thang theo tầng + lỗ sàn cho tầng kế trên (`stairs_plan` quyết khớp ±10 mm).

    Chỉ tầng trong `built` (có tường để dựng): cầu thang của tầng không tường không ghi `built`, không khoét tầng trên.
    """
    plans: dict[str, StairPlan] = {}
    upper_holes: dict[str, list[Polygon]] = {}
    for i, f in enumerate(visible):
        stairs = [x for x in f["layer"].get("furniture", []) if x.get("kind") == "stair" and not x.get("suggested")]
        if not stairs or f["levelId"] not in built:
            continue
        upper = visible[i + 1] if i + 1 < len(visible) else None
        sp = stairs_plan(stairs, dict(f), dict(upper) if upper else None, ctx.mats, ctx.book)
        plans[f["levelId"]] = sp
        if upper is not None and sp.upper_slab_holes:
            upper_holes.setdefault(upper["levelId"], []).extend(sp.upper_slab_holes)
    return plans, upper_holes


def _open_terraces(floors: Sequence[Mapping[str, Any]]) -> frozenset[tuple[str, str]]:
    """`(levelId, roomId)` của phòng `loggia` không có phòng nào của tầng cao hơn nằm trên (xét một điểm giữa phòng).

    Như `openTerraceCeilings` của AppFront. `floors` xếp từ thấp lên cao.
    shortcut: không xét mái vì bản GLB này chưa dựng mái; khi dựng mái thì lô gia dưới mái phải giữ trần.
    """
    out: set[tuple[str, str]] = set()
    cover: list[Polygon] = []
    for f in reversed(floors):
        rooms = [r for r in f["layer"].get("rooms", []) if len(r.get("outline") or ()) >= 3]
        for room in rooms:
            middle = room_polygons([room])[0].representative_point()
            if room.get("usage") == "loggia" and not any(shape.contains(middle) for shape in cover):
                out.add((f["levelId"], room["id"]))
        cover += room_polygons(rooms)
    return frozenset(out)


def _open_voids(floors: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], tuple[str, Polygon]]:
    """Ô thông tầng, giếng trời có phòng ngay bên dưới: `(levelId, roomId) → (levelId tầng dưới, đa giác)`.

    Ô không có sàn và trần tầng dưới thủng tại đó, như `openVoidFloors` của AppFront; giếng trời tầng thấp nhất giữ nền.
    """
    out: dict[tuple[str, str], tuple[str, Polygon]] = {}
    for below, f in itertools.pairwise(floors):
        under = room_polygons(below["layer"].get("rooms", []))
        for room in f["layer"].get("rooms", []):
            shape = next(iter(room_polygons([room])), None)
            if shape is None or not _VOID_NAME.match(str(room.get("name") or "").strip()):
                continue
            if any(other.contains(shape.representative_point()) for other in under):
                out[f["levelId"], room["id"]] = (below["levelId"], shape)
    return out


def _room_prisms(
    sl: SlabPlan, rooms: list[dict[str, Any]], level: str, ceiling_holes: list[Polygon], ctx: _Ctx
) -> list[dict[str, Any]]:
    """Sàn hoàn thiện và trần theo phòng; sân ngoài trời (theo editor) không có trần, ghi `skipped info`."""
    by_room = {r["id"]: r for r in rooms}
    out: list[dict[str, Any]] = []
    for fin in sl.finishes:
        rid, room = fin["roomId"], by_room[fin["roomId"]]
        key = ctx.mats.resolve(room.get("floorMaterial"), "floor", level, rid, ctx.book, ctx.mats.floor_default(room))
        out += _prisms(
            fin["geom"],
            _Part(f"Floor_{rid}", level, "Floors", "floor", rid),
            (0.0, FINISH_FLOOR_M),
            _same(key),
            ctx.book,
        )
        ctx.book.add(level, "room", rid, "built", "info")
    for c in sl.ceilings:
        rid, room = c["roomId"], by_room[c["roomId"]]
        if ctx.mats.is_outdoor(room) or (level, rid) in ctx.terraces:
            ctx.book.add(level, "ceiling", rid, "skipped", "info", "sân ngoài trời, editor không dựng trần")
            continue
        geom = _minus(c["geom"], ceiling_holes)
        if geom.is_empty:
            ctx.book.add(
                level, "ceiling", rid, "degraded", "minor", "trần phòng nằm trọn trong lỗ cầu thang hay ô thông tầng"
            )
            continue
        key = ctx.mats.resolve(room.get("ceilingMaterial"), "ceiling", level, rid, ctx.book)
        part = _Part(f"Ceiling_{rid}", level, "Ceilings", "ceiling", rid)
        out += _prisms(geom, part, (c["z"], c["z"] + CEILING_T_M), _same(key), ctx.book)
    return out


def _level(
    f: Mapping[str, Any],
    wp: WallPlan,
    plan: dict[str, Any],
    ctx: _Ctx,
    sp: StairPlan | None,
    floor_holes: list[Polygon],
) -> None:
    """Thêm lăng trụ/hộp khoét/assembly/instance của một tầng hiện vào `plan`; tầng không tường → `critical`."""
    lid, layer, height = f["levelId"], f["layer"], f["heightMm"] / 1000
    for roof in layer.get("roofs", []):
        ctx.book.add(lid, "roof", roof.get("id", lid), "skipped", "major", "mái chưa hỗ trợ trong M1")
    if not wp.pieces:
        ctx.book.add(lid, "level", lid, "skipped", "critical", "tầng không có tường")
        return
    walls, rooms, openings = layer.get("walls", []), layer.get("rooms", []), layer.get("openings", [])
    wall_prisms = _wall_prisms(wp, walls, room_polygons(rooms), lid, ctx)
    floored = [room for room in rooms if (lid, room["id"]) not in ctx.voids]
    voids = [room for room in rooms if (lid, room["id"]) in ctx.voids]
    sl = slab_plan(floored, wp.union, lid, height, ctx.book, floor_holes)
    if voids:  # ô thông không có sàn nhưng vẫn có trần của tầng nó
        sl = replace(sl, ceilings=[*sl.ceilings, *slab_plan(voids, wp.union, lid, height, ctx.book, []).ceilings])
    slab = _same(ctx.mats.resolve(None, "slab", lid, lid, ctx.book))
    slab_part = _Part(f"Slab_{lid}", lid, "Slabs", "slab", lid)
    plan["prisms"] += wall_prisms + _prisms(
        _minus(sl.structural, floor_holes), slab_part, (-STRUCTURAL_SLAB_M, 0.0), slab, ctx.book
    )
    ceiling_holes = [shape for below, shape in ctx.voids.values() if below == lid]
    ceiling_holes += sp.own_ceiling_holes if sp else []
    plan["prisms"] += _room_prisms(sl, rooms, lid, ceiling_holes, ctx)
    cutters, assemblies = openings_plan(openings, wp, rooms, lid, ctx.mats, ctx.book)
    plan["cutters"] += _fan_cutters(cutters, wall_prisms, openings, lid, ctx.book)
    plan["assemblies"] += assemblies + (list(sp.assemblies) if sp else [])
    for item in layer.get("furniture", []):
        inst = ctx.assets.resolve_furniture(item, lid, ctx.book) if item.get("kind") != "stair" else None
        if inst is not None:
            plan["instances"].append(inst)


def _style_record(mats: MaterialResolver, style: str | None, book: RecordBook) -> None:
    """Ghi sổ khi dùng phong cách mặc định của gói: dự án chưa chọn → `info`, chọn phong cách gói không có → `minor`."""
    if not mats.style_fallback:
        return
    reason = (
        f"phong cách {style} không có trong gói, dùng phong cách mặc định {mats.style_id}"
        if style
        else f"dùng phong cách mặc định {mats.style_id} (dự án chưa chọn phong cách)"
    )
    book.add("", "style", str(mats.style_id), "built", "minor" if style else "info", reason)


def _level_row(f: Mapping[str, Any]) -> dict[str, Any]:
    """Dòng `levels[]` của plan.json (mét)."""
    hidden = bool(f["hiddenIn3d"])
    return {
        "id": f["levelId"],
        "name": f.get("name", ""),
        "elevation": f["elevationMm"] / 1000,
        "height": f["heightMm"] / 1000,
        "hidden": hidden,
    }


def build_plan(snapshot: Mapping[str, Any], pack: Mapping[str, Any]) -> dict[str, Any]:
    """plan.json đầy đủ cho một ảnh chụp; kết quả không phụ thuộc thứ tự tầng đầu vào.

    `pack` có khoá `materials`, `sceneMaterials`, `models`, `furnitureDefaults`, `editorDefaults`. Vật liệu không
    tham chiếu theo mặc định editor của `snapshot["sceneStyle"]`. Tầng ẩn trong 3D có dòng `levels[]` nhưng không dựng.
    Trong một tầng, thứ tự hộp khoét/instance/bản ghi theo thứ tự danh sách trong `layer` (ảnh chụp giữ nguyên thứ tự
    tài liệu đã lưu), nên cùng ảnh chụp cho cùng kế hoạch.
    """
    style = snapshot.get("sceneStyle")
    mats = MaterialResolver(
        pack.get("materials", {}), pack.get("sceneMaterials", {}), pack.get("editorDefaults"), style
    )
    floors = sorted(snapshot["floors"], key=lambda f: (f["order"], f["levelId"]))
    assets = AssetResolver(pack.get("models", {}), pack.get("furnitureDefaults", {}))
    ctx = _Ctx(mats, assets, RecordBook(), _open_terraces(floors), _open_voids(floors))
    _style_record(mats, style, ctx.book)
    plan: dict[str, Any] = {"schemaVersion": SCHEMA_VERSION, "units": "m", "levels": [], "materials": {}}
    plan.update({k: [] for k in ("prisms", "cutters", "assemblies", "instances", "records")})
    visible = [f for f in floors if not f["hiddenIn3d"]]
    wps = {
        f["levelId"]: wall_plan(f["layer"].get("walls", []), f["levelId"], f["heightMm"] / 1000, ctx.book)
        for f in visible
    }
    stair_plans, upper_holes = _stairs(visible, {lid for lid, wp in wps.items() if wp.pieces}, ctx)
    for f in floors:
        lid = f["levelId"]
        plan["levels"].append(_level_row(f))
        if f["hiddenIn3d"]:
            ctx.book.add(lid, "level", lid, "skipped", "info", "tầng đang ẩn trong 3D, không dựng")
        else:
            _level(f, wps[lid], plan, ctx, stair_plans.get(lid), upper_holes.get(lid, []))
    versions = snapshot["versions"]
    plan["materials"] = mats.materials_table()
    plan["records"] = ctx.book.to_dicts()
    plan["stamps"] = {
        "snapshotSha": snapshot_sha(snapshot),
        "fingerprint": fingerprint(floors, versions, scene_style=style),
        "compiler": versions.get("compiler", ""),
        "pack": versions.get("pack", ""),
    }
    return plan
