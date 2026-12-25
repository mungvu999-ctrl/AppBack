"""Ô mở → cutter (hộp khoét tường) + assembly (bộ khung/cánh/kính mặc định) cho plan.json.

Toạ độ ra: mét, X = x_mm/1000, Y = -y_mm/1000, Z tính từ cốt sàn của tầng (tầng mang `elevation` riêng).
Mọi hộp của assembly (`boxes[].c`, `angle`) và mọi pivot (`at`, `angle`) đều ở toạ độ **tầng** (không phải toạ độ
cục bộ của cha); `parent` chỉ nói nút nào giữ hộp, Blender gắn cha giữ nguyên biến đổi thế giới.

Hệ trục của một ô mở: `d` = hướng tim tường từ `start` tới `end`, `n = (-d.y, d.x)` pháp tuyến trái; `u` đo dọc `d`
từ tâm ô mở, `v` đo dọc `n`. `offsetMm` là mép trái ô mở tính từ `start` (như `span_points` của `spatial.arc`).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, Final

from shapely.geometry import Point, Polygon

from packages.domain.model_export import defaults
from packages.domain.model_export.materials import MaterialResolver, Role
from packages.domain.model_export.plan.walls import WallPlan
from packages.domain.model_export.records import RecordBook, Severity
from packages.domain.model_export.units import room_polygons, rounded

Mat = Callable[[Role], str]
"""Hàm tra khoá vật liệu theo vai trò của một ô mở (`MaterialResolver.picker`)."""

CUTTER_EXTRA_M: Final = 0.2
"""Hộp khoét dày hơn tường 0,2 m để boolean không để lại màng mỏng."""
EDGE_TOL_MM: Final = 1
"""Ô mở vượt đầu/cao tường quá ngần này (mm) thì ghi `degraded major` (cùng ngưỡng 1 mm với lát H4 của `PUT layer`)."""
INSIDE_PROBE_M: Final = 0.15
"""Điểm dò phía phòng: cách mặt tường ngần này theo pháp tuyến."""
HANDLE_HEIGHT_M: Final = 1.0
"""Tay nắm cao 1 m trên ngưỡng (giá trị prototype-v2)."""
HANDLE_INSET_M: Final = 0.09
"""Tâm tay nắm cách mép cánh phía khoá 90 mm."""
HANDLE_SIZE_M: Final = (0.13, 0.016, 0.018)
"""Tay nắm 130 x 16 x 18 mm, đặt sát mặt cánh nên nhô khỏi mặt cánh đúng bề dày 16 mm."""
SASH_STAGGER_M: Final = 0.025
"""Hai cánh cửa sổ lệch nhau 25 mm theo pháp tuyến."""
SASH_GAP_M: Final = 0.02
"""Kính cánh cửa sổ nhỏ hơn ô cánh 20 mm mỗi chiều."""
SILL_DEPTH_M: Final = 0.06
SILL_OFFSET_M: Final = 0.02
"""Bậu đá sâu 60 mm, tâm cách mặt tường 20 mm về phía phòng: nhô ra 50 mm, ngập vào tường 10 mm."""
SILL_EXTRA_LEN_M: Final = 0.06
"""Bậu dài hơn ô mở 60 mm (30 mm mỗi bên)."""
TOO_SMALL: Final = "ô mở quá nhỏ cho bộ khung mặc định, chỉ khoét lỗ"
"""Lý do khi bộ khung mặc định sinh hộp kích thước ≤ 0 (cửa đi ≤ 90 mm, cửa lùa < 290 mm, cửa sổ < 120 mm…)."""


def openings_plan(
    openings: list[dict[str, Any]],
    wall_plan: WallPlan,
    rooms: list[dict[str, Any]],
    level_id: str,
    materials: MaterialResolver,
    book: RecordBook,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Trả `(cutters, assemblies)` của một tầng; ghi sổ đúng một bản ghi cho mỗi ô mở.

    `wall_plan.pieces`: mảnh tường (`id`, `centreline` ((x, y), (x, y)) mét, `thicknessM`, `heightM`, `curved`).
    `rooms`: phòng của tài liệu (outline mm), để biết phía trong cho bậu cửa sổ. Ô mở vượt đầu/cao tường giữ nguyên
    toạ độ (không kẹp) và ghi `degraded major`.
    """
    walls = {p["id"]: p for p in wall_plan.pieces}
    room_polys = room_polygons(rooms)
    cutters: list[dict[str, Any]] = []
    assemblies: list[dict[str, Any]] = []
    for o in openings:
        kind = o["kind"]
        wall = walls.get(o.get("wallId"))
        reason = _skip_reason(o, wall)
        if reason or wall is None:
            book.add(level_id, kind, o["id"], "skipped", "major", reason)
            continue
        frame = _frame(o, wall)
        cutters.append(_cutter(o, wall, frame))
        problems = _overrun(o, wall, frame)
        if kind == "door" and o.get("swing") == "fixed":  # lối thông: chỉ khoét tường, không khung không cánh
            _record(book, level_id, kind, o["id"], problems)
            continue
        frame["inside"] = _inside_sign(frame, wall["thicknessM"], room_polys)
        mat = materials.picker(level_id, o["id"], book)
        asm = _window(o, wall, frame, mat, level_id) if kind == "window" else _door(o, wall, frame, mat, level_id)
        if any(min(b["size"]) <= 0 for b in asm["boxes"]):
            problems.append(("minor", TOO_SMALL))
        else:
            assemblies.append(asm)
            if o.get("doorStyle") == "folding":
                problems.append(("minor", "cửa xếp dựng như 2 tấm"))
        _record(book, level_id, kind, o["id"], problems)
    return cutters, assemblies


def _skip_reason(o: dict[str, Any], wall: dict[str, Any] | None) -> str:
    """Lý do bỏ ô mở: không tường chủ, tường cong, rộng/cao ≤ `MIN_OPENING_MM`; rỗng = dựng được."""
    if wall is None:
        return "không có tường chủ"
    if wall.get("curved"):
        return "ô mở trên tường cong chưa hỗ trợ"
    if o["widthMm"] <= defaults.MIN_OPENING_MM or o["heightMm"] <= defaults.MIN_OPENING_MM:
        return f"ô mở rộng/cao ≤ {defaults.MIN_OPENING_MM} mm"
    return ""


def _frame(o: dict[str, Any], wall: dict[str, Any]) -> dict[str, Any]:
    """Khung toạ độ của ô mở: tâm đáy `c`, hướng `d`, pháp tuyến `n`, góc, kích thước (mét), chiều dài tường."""
    (sx, sy), (ex, ey) = wall["centreline"]
    length = math.hypot(ex - sx, ey - sy)
    dx, dy = (ex - sx) / length, (ey - sy) / length
    w, off = o["widthMm"] / 1000, o["offsetMm"] / 1000
    return {
        "c": (sx + dx * (off + w / 2), sy + dy * (off + w / 2)),
        "d": (dx, dy),
        "n": (-dy, dx),
        "angle": math.atan2(dy, dx),
        "w": w,
        "h": o["heightMm"] / 1000,
        "sill": o["sillHeightMm"] / 1000,
        "length": length,
    }


def _world(f: dict[str, Any], u: float, v: float) -> tuple[float, float]:
    """Điểm (u, v) của khung ô mở → toạ độ tầng (mét)."""
    return (f["c"][0] + f["d"][0] * u + f["n"][0] * v, f["c"][1] + f["d"][1] * u + f["n"][1] * v)


def _cutter(o: dict[str, Any], wall: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    """Hộp khoét đúng toạ độ tài liệu, không kẹp vào tường."""
    return {
        "target": f"Wall_{wall['id']}",
        "box": {
            "c": rounded(*f["c"], f["sill"] + f["h"] / 2),
            "size": rounded(f["w"], wall["thicknessM"] + CUTTER_EXTRA_M, f["h"]),
            "angle": round(f["angle"], 6),
        },
        "appId": o["id"],
    }


def _overrun(o: dict[str, Any], wall: dict[str, Any], f: dict[str, Any]) -> list[tuple[Severity, str]]:
    """Ô mở vượt đầu tường / vượt cao tường quá `EDGE_TOL_MM` → vấn đề `major` (toạ độ giữ nguyên)."""
    problems: list[tuple[Severity, str]] = []
    over = max(-o["offsetMm"], o["offsetMm"] + o["widthMm"] - f["length"] * 1000, 0)
    if over > EDGE_TOL_MM:
        problems.append(("major", f"ô mở vượt đầu tường {round(over)} mm"))
    over_top = o["sillHeightMm"] + o["heightMm"] - wall["heightM"] * 1000
    if over_top > EDGE_TOL_MM:
        problems.append(("major", f"ô mở vượt cao tường {round(over_top)} mm"))
    return problems


def _record(book: RecordBook, level_id: str, kind: str, oid: str, problems: list[tuple[Severity, str]]) -> None:
    """Một bản ghi mỗi ô mở: nặng nhất trong `problems` quyết định mức; không vấn đề → `built info`."""
    if not problems:
        book.add(level_id, kind, oid, "built", "info")
        return
    severity: Severity = "major" if any(s == "major" for s, _ in problems) else "minor"
    book.add(level_id, kind, oid, "degraded", severity, "; ".join(r for _, r in problems))


def _inside_sign(f: dict[str, Any], thickness: float, room_polys: list[Polygon]) -> int:
    """+1 nếu phía `+n` của tường có phòng, -1 nếu chỉ phía `-n` có, +1 khi không biết (cả hai/không phía nào)."""
    probe = thickness / 2 + INSIDE_PROBE_M

    def has_room(sign: int) -> bool:
        """Điểm dò ở phía `sign · n` nằm trong một phòng."""
        pt = Point(*_world(f, 0, probe * sign))
        return any(p.contains(pt) for p in room_polys)

    return -1 if not has_room(1) and has_room(-1) else 1


def _root(
    o: dict[str, Any], wall: dict[str, Any], f: dict[str, Any], level_id: str, group: str, prefix: str
) -> dict[str, Any]:
    """Nút gốc assembly kèm `props` mà Blender ghi vào extras (id, kiểu, kích thước, tường chủ, nguồn gốc)."""
    return {
        "name": f"{prefix}_{o['id']}",
        "level": level_id,
        "group": group,
        "appId": o["id"],
        "props": {
            "appId": o["id"],
            "kind": o.get("kind"),
            "swing": o.get("swing") or "",
            "doorStyle": o.get("doorStyle") or "",
            "reversed": bool(o.get("reversed")),
            "widthM": round(f["w"], 4),
            "heightM": round(f["h"], 4),
            "sillM": round(f["sill"], 4),
            "hostWall": wall["id"],
            "prov_position": "document",
            "prov_assembly": "default",
        },
        "pivots": [],
        "boxes": [],
    }


def _box(
    asm: dict[str, Any],
    parent: str,
    name: str,
    f: dict[str, Any],
    at: tuple[float, float, float],
    size: tuple[float, ...],
    material: str,
) -> None:
    """Thêm hộp tâm tại `at` = (u, v, z) trong khung ô mở (z là tâm hộp), xoay theo tường."""
    asm["boxes"].append(
        {
            "name": name,
            "parent": parent,
            "c": rounded(*_world(f, at[0], at[1]), at[2]),
            "size": rounded(*size),
            "angle": round(f["angle"], 6),
            "material": material,
            "props": {"prov_assembly": "default"},
        }
    )


def _pivot(name: str, f: dict[str, Any], u: float, v: float, z: float, props: dict[str, Any]) -> dict[str, Any]:
    """Pivot (nút rỗng) tại (u, v, z) khung ô mở, xoay theo tường."""
    return {
        "name": name,
        "at": rounded(*_world(f, u, v), z),
        "angle": round(f["angle"], 6),
        "props": {**props, "prov_assembly": "default"},
    }


def _operable(swing: Any) -> str:
    """Kiểu chuyển động của cánh: `sliding` → `slide`, `fixed` → `fixed` (cửa sổ cố định), còn lại `hinge`."""
    return {"sliding": "slide", "fixed": "fixed"}.get(str(swing), "hinge")


def _door(o: dict[str, Any], wall: dict[str, Any], f: dict[str, Any], mat: Mat, level_id: str) -> dict[str, Any]:
    """Cửa đi: khung lót + nẹp hai mặt + ngưỡng; bản lề có pivot ở bản lề; lùa/âm tường/xếp = 2 tấm."""
    asm = _root(o, wall, f, level_id, "Doors", "Door")
    root, t, w, h, z0 = asm["name"], wall["thicknessM"], f["w"], f["h"], f["sill"]
    lin, tw, tt = defaults.DOOR_LINING_M, defaults.DOOR_TRIM_W_M, defaults.DOOR_TRIM_T_M
    _box(asm, root, f"{root}_JambL", f, (-w / 2 + lin / 2, 0, z0 + h / 2), (lin, t, h), mat("frame"))
    _box(asm, root, f"{root}_JambR", f, (w / 2 - lin / 2, 0, z0 + h / 2), (lin, t, h), mat("frame"))
    _box(asm, root, f"{root}_Head", f, (0, 0, z0 + h - lin / 2), (w, t, lin), mat("frame"))
    for side, tag in ((1, "A"), (-1, "B")):
        v, zt = side * (t / 2 + tt / 2), z0 + (h + tw) / 2
        _box(asm, root, f"{root}_TrimL{tag}", f, (-w / 2 - tw / 2, v, zt), (tw, tt, h + tw), mat("frame"))
        _box(asm, root, f"{root}_TrimR{tag}", f, (w / 2 + tw / 2, v, zt), (tw, tt, h + tw), mat("frame"))
        _box(asm, root, f"{root}_TrimH{tag}", f, (0, v, z0 + h + tw / 2), (w + 2 * tw, tt, tw), mat("frame"))
    th = defaults.DOOR_THRESHOLD_M
    _box(asm, root, f"{root}_Threshold", f, (0, 0, z0 - th / 2), (w, t, th), mat("stone"))
    cw, ch = w - 2 * lin, h - lin
    if o.get("swing") == "sliding":
        _panels(asm, f, cw, ch, z0, mat)
    else:
        _leaves(asm, o, f, cw, ch, z0, mat)
    return asm


def _panels(asm: dict[str, Any], f: dict[str, Any], cw: float, ch: float, z0: float, mat: Mat) -> None:
    """2 tấm khung kim loại + kính lệch nhau theo pháp tuyến (cửa lùa, âm tường, xếp)."""
    root, half, bar = asm["name"], cw / defaults.SLIDING_DOOR_PANELS, defaults.WINDOW_FRAME_W_M
    leaf_t = defaults.DOOR_LEAF_T_M
    for k in range(defaults.SLIDING_DOOR_PANELS):
        name = f"{root}_Panel{k}"
        u, v = -cw / 2 + half / 2 + k * half, (k - 0.5) * leaf_t
        asm["pivots"].append(_pivot(name, f, u, v, z0, {"operable": "slide", "kind": "door-panel"}))
        _box(asm, name, f"{name}_Frame", f, (u, v, z0 + ch / 2), (half, leaf_t, ch), mat("metal"))
        glass = (half - 2 * bar, defaults.GLASS_T_M, ch - 2 * bar)
        _box(asm, name, f"{name}_Glass", f, (u, v, z0 + ch / 2), glass, mat("glass"))


def _leaves(
    asm: dict[str, Any], o: dict[str, Any], f: dict[str, Any], cw: float, ch: float, z0: float, mat: Mat
) -> None:
    """Cánh bản lề: `left` bản lề đầu -u, `right` đầu +u, `double` hai cánh bản lề hai đầu; pivot đặt ở bản lề."""
    swing = o.get("swing")
    hinges = (-1, 1) if swing == "double" else ((1,) if swing == "right" else (-1,))
    lw = cw / len(hinges)
    root, leaf_t = asm["name"], defaults.DOOR_LEAF_T_M
    for k, hs in enumerate(hinges):
        name = f"{root}_Leaf{k}"
        hinge_u = hs * cw / 2
        props = {"operable": _operable(swing), "kind": "door-leaf", "hinge": "right" if hs > 0 else "left"}
        asm["pivots"].append(_pivot(name, f, hinge_u, 0, z0, props))
        _box(asm, name, f"{name}_Slab", f, (hinge_u - hs * lw / 2, 0, z0 + ch / 2), (lw, leaf_t, ch), mat("door_leaf"))
        handle_u = hinge_u - hs * (lw - HANDLE_INSET_M)
        for side, tag in ((1, "A"), (-1, "B")):
            at = (handle_u, side * (leaf_t + HANDLE_SIZE_M[1]) / 2, z0 + HANDLE_HEIGHT_M)
            _box(asm, name, f"{name}_Handle{tag}", f, at, HANDLE_SIZE_M, mat("metal"))


def _window(o: dict[str, Any], wall: dict[str, Any], f: dict[str, Any], mat: Mat, level_id: str) -> dict[str, Any]:
    """Cửa sổ: khung 50 x 70, `sliding`/`double` 2 cánh, còn lại 1 cánh; kính 8 mm; bậu đá phía phòng."""
    asm = _root(o, wall, f, level_id, "Windows", "Window")
    root, t, w, h, z0 = asm["name"], wall["thicknessM"], f["w"], f["h"], f["sill"]
    fw, fd = defaults.WINDOW_FRAME_W_M, defaults.WINDOW_FRAME_D_M
    zc = z0 + h / 2
    _box(asm, root, f"{root}_FrameL", f, (-w / 2 + fw / 2, 0, zc), (fw, fd, h), mat("window_frame"))
    _box(asm, root, f"{root}_FrameR", f, (w / 2 - fw / 2, 0, zc), (fw, fd, h), mat("window_frame"))
    _box(asm, root, f"{root}_FrameT", f, (0, 0, z0 + h - fw / 2), (w, fd, fw), mat("window_frame"))
    _box(asm, root, f"{root}_FrameB", f, (0, 0, z0 + fw / 2), (w, fd, fw), mat("window_frame"))
    swing = o.get("swing")
    count = 2 if swing in ("sliding", "double") else 1
    iw, ih = w - 2 * fw, h - 2 * fw
    sw = iw / count
    operable = _operable(swing)
    for k in range(count):
        name = f"{root}_Sash{k}"
        u = -iw / 2 + sw / 2 + k * sw
        v = (k - 0.5) * SASH_STAGGER_M if count > 1 else 0.0
        asm["pivots"].append(_pivot(name, f, u, v, z0, {"operable": operable, "kind": "window-sash"}))
        glass = (sw - SASH_GAP_M, defaults.GLASS_T_M, ih - SASH_GAP_M)
        _box(asm, name, f"{name}_Glass", f, (u, v, zc), glass, mat("window_glass"))
    sill_t = defaults.WINDOW_SILL_T_M
    at = (0, f["inside"] * (t / 2 + SILL_OFFSET_M), z0 - sill_t / 2)
    _box(asm, root, f"{root}_Sill", f, at, (w + SILL_EXTRA_LEN_M, SILL_DEPTH_M, sill_t), mat("stone"))
    return asm
