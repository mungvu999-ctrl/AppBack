"""Dạng `plan.json` (giao diện kế hoạch → bộ thực thi Blender) và bộ kiểm của nó.

Toạ độ: mét, X = x_mm/1000, Y = -y_mm/1000, Z hướng lên và tính trong tầng (từ mặt sàn tầng; worker cộng
`levels[].elevation`). Trong assembly, `boxes[].c`, `pivots[].at` và mọi `angle` ở **hệ toạ độ tầng**, không tương đối
với cha; `parent` chỉ để nhóm. `angle` quay quanh Z (radian). Lăng trụ có thể mang `caps`: tam giác CCW [i, j, k] của
mặt trên/dưới, chỉ số vào đỉnh các `rings` nối liền (Delaunay ràng buộc, không tam giác diện tích 0; worker đảo chiều
cho mặt dưới). `boxes[].pitch` (radian, tuỳ chọn) nghiêng hộp quanh trục rộng của chính nó, dương = đầu +X nâng lên
(cốn thang, kính lan can, tay vịn). Hộp và pivot có thể mang dict `props` (extras glTF).

Tên lăng trụ duy nhất trong một tầng (id tài liệu có thể trùng giữa các tầng); hộp khoét mang `level` và `target` =
tên lăng trụ của chính tầng đó, bộ thực thi tra theo cặp `(level, name)`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, TypedDict

SCHEMA_VERSION: Final = 1
"""Phiên bản lược đồ `plan.json` mà bộ dựng sinh và `validate_plan` nhận."""
REQUIRED: Final = (
    "schemaVersion",
    "units",
    "levels",
    "materials",
    "prisms",
    "cutters",
    "assemblies",
    "instances",
    "records",
    "stamps",
)
MATERIAL_KEYS: Final = ("label", "editorRef", "color", "roughness", "metallic", "transmission", "sizeM", "maps", "prov")


class Plan(TypedDict):
    """Gốc `plan.json` (`schemaVersion` 1); các mục lồng là dict, dạng ghi ở docstring module."""

    schemaVersion: int
    units: str
    levels: list[dict[str, Any]]
    materials: dict[str, dict[str, Any]]
    prisms: list[dict[str, Any]]
    cutters: list[dict[str, Any]]
    assemblies: list[dict[str, Any]]
    instances: list[dict[str, Any]]
    records: list[dict[str, Any]]
    stamps: dict[str, str]


def _material_refs(plan: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(tên chủ, khoá vật liệu) của mọi chỗ tham chiếu vật liệu trong lăng trụ và hộp của assembly."""
    refs = []
    for p in plan["prisms"]:
        fm = p["faceMaterials"]
        refs += [(p["name"], fm[k]) for k in ("side", "top", "bottom")]
        refs += [(p["name"], s["material"]) for s in fm.get("sideByRoom", [])]
    for a in plan["assemblies"]:
        refs += [(b["name"], b["material"]) for b in a.get("boxes", [])]
    return refs


def _check_item(item: Mapping[str, Any]) -> None:
    """`pitch` (nếu có) phải là số, `props` (nếu có) phải là dict — sai → `ValueError`."""
    pitch = item.get("pitch")
    if pitch is not None and (isinstance(pitch, bool) or not isinstance(pitch, (int, float))):
        raise ValueError(f"{item.get('name')}: pitch phải là số (radian)")
    if not isinstance(item.get("props", {}), dict):
        raise ValueError(f"{item.get('name')}: props phải là dict")


def _check_caps(prism: Mapping[str, Any]) -> None:
    """`caps` (nếu có): bộ ba chỉ số nằm trong số đỉnh của các `rings` nối liền — sai → `ValueError`."""
    n = sum(len(r) for r in prism.get("rings", []))
    for tri in prism.get("caps") or []:
        if len(tri) != 3 or any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n for i in tri):
            raise ValueError(f"{prism['name']}: caps có chỉ số ngoài phạm vi: {tri}")


def _check_materials(plan: Mapping[str, Any]) -> None:
    """Mỗi vật liệu đủ `MATERIAL_KEYS`; mọi chỗ trỏ tới vật liệu đều có trong bảng — sai → `ValueError`."""
    for key, m in plan["materials"].items():
        lacking = [k for k in MATERIAL_KEYS if k not in m]
        if lacking:
            raise ValueError(f"vật liệu {key} thiếu: {', '.join(lacking)}")
    for owner, key in _material_refs(plan):
        if key not in plan["materials"]:
            raise ValueError(f"{owner} dùng vật liệu không có: {key}")


def _check_cutters(plan: Mapping[str, Any]) -> None:
    """Tên lăng trụ không trùng trong một tầng; mỗi cutter trỏ tới lăng trụ có thật cùng tầng — sai → `ValueError`."""
    names: set[tuple[str, str]] = set()
    for p in plan["prisms"]:
        key = (p["level"], p["name"])
        if key in names:
            raise ValueError(f"prism trùng tên trong tầng {key[0]}: {key[1]}")
        names.add(key)
    for c in plan["cutters"]:
        if (c.get("level"), c["target"]) not in names:
            raise ValueError(f"cutter {c.get('appId')} trỏ tới prism không có ở tầng {c.get('level')}: {c['target']}")


def validate_plan(plan: Mapping[str, Any]) -> None:
    """`ValueError` khi thiếu khoá, sai `schemaVersion`, vật liệu thiếu trường hay bị trỏ tới mà không có, `pitch`/
    `props`/`caps` sai dạng, hoặc cutter trỏ tới lăng trụ không có. Worker gọi trước khi giao cho Blender."""
    missing = [k for k in REQUIRED if k not in plan]
    if missing:
        raise ValueError(f"plan thiếu khoá: {', '.join(missing)}")
    if plan["schemaVersion"] != SCHEMA_VERSION:
        raise ValueError(f"schemaVersion {plan['schemaVersion']} không hỗ trợ")
    _check_materials(plan)
    for a in plan["assemblies"]:
        for item in [*a.get("boxes", []), *a.get("pivots", [])]:
            _check_item(item)
    for p in plan["prisms"]:
        _check_caps(p)
    _check_cutters(plan)
