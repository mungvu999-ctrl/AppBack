"""Định dạng gói vật liệu/mẫu của bộ xuất (HOP-DONG-M1 §8) — nguồn chung cho CLI nạp gói và worker tải gói.

Gói là một thư mục: `manifest.json` = `{version, createdAt, sources, files: {đường tương đối: sha256}, missing: […]}`
và mọi tệp liệt kê trong `files` (bảng JSON ở `PACK_TABLES`, ảnh `textures/…`, mẫu `models/…`). `missing[]` là mục
nguồn không có — chỉ để báo, gói vẫn dùng được.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from packages.domain.model_export.plan.schema import inside_pack
from packages.domain.model_export.records import Record

__all__ = [
    "MANIFEST",
    "MANIFEST_MAX_BYTES",
    "PACK_TABLES",
    "Manifest",
    "file_sha256",
    "parse_manifest",
    "table_missing",
]

MANIFEST: Final = "manifest.json"
MANIFEST_MAX_BYTES: Final = 4 * 1024 * 1024
"""Trần cỡ `manifest.json` — CLI từ chối nạp, worker từ chối đọc (gói thật vài trăm mục, ~50 KB)."""
PACK_TABLES: Final = {
    "materials": "materials.json",
    "sceneMaterials": "scene-materials.json",
    "models": "models.json",
    "furnitureDefaults": "furniture-defaults.json",
    "editorDefaults": "editor-defaults.json",
}
"""Khoá `pack` mà `build_plan` đọc → tên tệp bảng trong gói."""
_SHA256: Final = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Manifest:
    """Manifest đã kiểm: phiên bản, sha256 từng tệp theo đường tương đối, mục nguồn thiếu."""

    version: str
    files: Mapping[str, str]
    missing: tuple[str, ...]


def parse_manifest(data: bytes) -> Manifest:
    """Đọc `manifest.json`; sai dạng → `ValueError` nêu chỗ sai.

    Kiểm: object JSON, `version` chuỗi khác rỗng, `files` là dict đường-trong-gói → sha256 hex thường 64 ký tự (không
    chứa chính `manifest.json`), `missing` (tuỳ chọn) là danh sách.
    """
    try:
        raw = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"manifest không phải JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("manifest phải là object JSON")
    version, files, missing = raw.get("version"), raw.get("files"), raw.get("missing", [])
    if not isinstance(version, str) or not version:
        raise ValueError("manifest thiếu version")
    if not isinstance(files, dict) or not isinstance(missing, list):
        raise ValueError("manifest: files phải là dict, missing phải là danh sách")
    bad = [str(rel) for rel, sha in files.items() if not _file_entry_ok(rel, sha)]
    if bad:
        raise ValueError(f"manifest có mục files sai dạng: {', '.join(sorted(bad))}")
    return Manifest(version, dict(files), tuple(str(m) for m in missing))


def _file_entry_ok(rel: object, sha: object) -> bool:
    """Một mục `files` hợp lệ: đường trong gói khác `manifest.json`, sha256 hex thường."""
    return inside_pack(rel) and rel != MANIFEST and isinstance(sha, str) and _SHA256.fullmatch(sha) is not None


def file_sha256(path: Path) -> str:
    """sha256 hex (thường) của tệp như manifest ghi, đọc theo khúc (mẫu GLB tới vài chục MB)."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def table_missing(version: str, name: str) -> Record:
    """Bản ghi `major` khi gói `version` không có (hay hỏng) bảng `name`: `build_plan` chạy với bảng rỗng."""
    return Record("", "pack", name, "degraded", "major", f"gói xuất {version} thiếu bảng {name}")
