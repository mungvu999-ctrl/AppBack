"""Đầu ra của một lượt xuất: kiểm `model.glb`/`geometry.json` của Blender, dựng `report.json` và `CREDITS.txt`.

Hàm thuần trên tệp/dict (không kho, không DB); `tasks.compile_model_export` ghép chúng.
"""

from __future__ import annotations

import json
import struct
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final

from apps.api.model_export.state import MODEL_EXPORT_OUTPUT_INVALID
from packages.domain.model_export.quality import quality_of
from packages.domain.model_export.records import Record, Severity
from packages.messaging import PermanentError

__all__ = [
    "PASCAL_LICENSE",
    "all_records",
    "build_report",
    "check_glb",
    "credits_text",
    "geometry_records",
    "read_geometry",
]

CRITICAL_KINDS: Final = frozenset(("wall", "slab", "floor", "ceiling"))
"""Tường, sàn kết cấu, sàn hoàn thiện, trần: hở hoặc suy biến → `critical`; kiến trúc khác → `major`."""
SEVERITY_RANK: Final = {"critical": 0, "major": 1, "minor": 2, "info": 3}
REPORT_MAX_BYTES: Final = 1024 * 1024
PASCAL_LICENSE: Final = "LICENSE-PASCAL-MIT.txt"
"""Nguyên văn giấy phép MIT của mẫu Pascal trong gói; MIT đòi kèm văn bản này khi phân phối mẫu."""
_GLB_HEADER: Final = struct.Struct("<4sIII4s")


def check_glb(path: Path, max_bytes: int) -> int:
    """Kích thước `model.glb` khi hợp lệ: magic `glTF`, version 2, độ dài header khớp tệp, khúc đầu là JSON parse
    được, trong trần byte. Sai → `MODEL_EXPORT_OUTPUT_INVALID`."""
    size = path.stat().st_size if path.is_file() else 0
    if not _GLB_HEADER.size <= size <= max_bytes:
        raise PermanentError(MODEL_EXPORT_OUTPUT_INVALID)
    with path.open("rb") as handle:
        magic, version, length, chunk_len, chunk_type = _GLB_HEADER.unpack(handle.read(_GLB_HEADER.size))
        if (magic, version, length, chunk_type) != (b"glTF", 2, size, b"JSON") or chunk_len > size - _GLB_HEADER.size:
            raise PermanentError(MODEL_EXPORT_OUTPUT_INVALID)
        try:
            json.loads(handle.read(chunk_len))
        except ValueError:
            raise PermanentError(MODEL_EXPORT_OUTPUT_INVALID) from None
    return size


def read_geometry(path: Path) -> dict[str, Any]:
    """`geometry.json` của Blender; thiếu, hỏng hay sai dạng (`open`/`degenerateObjects`/`records` không phải danh
    sách) → `MODEL_EXPORT_OUTPUT_INVALID`."""
    try:
        geometry = json.loads(path.read_bytes())
    except (OSError, ValueError):
        raise PermanentError(MODEL_EXPORT_OUTPUT_INVALID) from None
    lists = ("open", "degenerateObjects", "records")
    if not isinstance(geometry, dict) or any(not isinstance(geometry.get(k, []), list) for k in lists):
        raise PermanentError(MODEL_EXPORT_OUTPUT_INVALID)
    return geometry


def _geometry_record(item: Mapping[str, Any], reason: str) -> Record:
    """Bản ghi `geometry` của đối tượng `item` (tầng lấy từ khoá `level` mà `compile_plan.bpy` ghi)."""
    severity: Severity = "critical" if item.get("kind") in CRITICAL_KINDS else "major"
    rid = item.get("appId") or item["name"]
    return Record(str(item.get("level") or ""), "geometry", rid, "degraded", severity, reason)


def geometry_records(geometry: Mapping[str, Any]) -> list[Record]:
    """Bản ghi từ kiểm hình học: đối tượng hở / có mặt suy biến; tường-sàn-trần → `critical`, khác → `major`."""
    out = [
        _geometry_record(o, f"{o['name']} hở: {o['boundary']} cạnh biên, {o['nonManifold']} cạnh không-manifold")
        for o in geometry.get("open", [])
    ]
    out += [
        _geometry_record(o, f"{o['name']} có {o['faces']} mặt suy biến") for o in geometry.get("degenerateObjects", [])
    ]
    return out


def _credit(name: str, spec: Mapping[str, Any]) -> str:
    """Một dòng `- tên: tác giả · giấy phép · nguồn`."""
    return f"- {name}: {spec.get('author', '')} · {spec['license']} · {spec.get('source', '')}"


def credits_text(plan: Mapping[str, Any], skipped: set[str], mit_text: str | None = None) -> str:
    """`CREDITS.txt`: mỗi mẫu được dựng/vật liệu có giấy phép một dòng (mẫu dùng chung gộp một dòng).

    Có mẫu MIT được dựng và gói có `LICENSE-PASCAL-MIT.txt` → nối nguyên văn giấy phép vào cuối.
    """
    built = [i for i in plan["instances"] if i["name"] not in skipped and (i.get("props") or {}).get("license")]
    lines = {_credit(i["model"], i["props"]) for i in built}
    lines |= {_credit(key, spec) for key, spec in plan["materials"].items() if spec.get("license")}
    body = "\n".join(["Nguồn mẫu và vật liệu trong tệp:", *sorted(lines)]) + "\n"
    if mit_text and any("MIT" in i["props"]["license"] for i in built):
        body += f"\nGiấy phép MIT của mẫu Pascal ({PASCAL_LICENSE}):\n\n{mit_text.rstrip()}\n"
    return body


def build_report(
    plan: Mapping[str, Any], records: Iterable[Mapping[str, Any]], geometry: Mapping[str, Any], stats: dict[str, Any]
) -> dict[str, Any]:
    """`report.json`: dấu phiên bản, chất lượng, bộ đếm `kind:status`, bản ghi nặng trước (vượt 1 MiB → cắt nửa
    danh sách bản ghi tới khi vừa), tóm tắt hình học, thống kê."""
    rows = list(records)
    ordered = sorted(rows, key=lambda r: SEVERITY_RANK.get(r["severity"], len(SEVERITY_RANK)))
    stamps = plan.get("stamps", {})
    report = {
        **{k: stamps.get(k) for k in ("snapshotSha", "fingerprint", "compiler", "pack")},
        "quality": quality_of(rows),
        "counts": dict(sorted(Counter(f"{r['kind']}:{r['status']}" for r in rows).items())),
        "records": ordered,
        "geometry": {
            "objects": geometry.get("objects", 0),
            "open": [o["name"] for o in geometry.get("open", [])],
            "degenerate": geometry.get("degenerate", 0),
        },
        "stats": {"tris": geometry.get("tris", 0), **stats},
    }
    while report["records"] and len(json.dumps(report, ensure_ascii=False).encode()) > REPORT_MAX_BYTES:
        report["records"] = report["records"][: len(report["records"]) // 2]
    return report


def all_records(
    plan: Mapping[str, Any], pack_records: Iterable[Record], geometry: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Sổ đầy đủ của lượt: bản ghi plan + gói + Blender (ảnh/mẫu thiếu) + kiểm hình học, dạng dict."""
    extra = [*pack_records, *geometry_records(geometry)]
    return [*plan["records"], *geometry.get("records", []), *(asdict(r) for r in extra)]
