"""Tải gói vật liệu/mẫu của bộ xuất từ kho về cache theo phiên bản, kiểm sha256 theo manifest (HOP-DONG-M1 §8).

Kho: `model-export-packs/{version}/…` (`model_export_pack_object`); định dạng ở `packages.domain.model_export.pack`.
Manifest đọc lại từ kho mỗi lượt (vài KB) — thiếu, sai dạng hay khác phiên bản → `MODEL_EXPORT_PACK_MISSING`. Bảng
thiếu/hỏng → bảng rỗng + bản ghi `major`. Ảnh/mẫu chỉ tải những tệp plan dùng; tệp không có trong kho, ngoài manifest
hay sai sha256 thì không có mặt trong cache, và `compile_plan.bpy` ghi bản ghi `major` cho nó (không im lặng).
Ghi cache qua tệp tạm + `os.replace`: hai worker cùng tải một tệp không làm hỏng nhau.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from apps.api.model_export.state import MODEL_EXPORT_PACK_MISSING
from packages.domain.model_export.pack import (
    MANIFEST,
    MANIFEST_MAX_BYTES,
    PACK_TABLES,
    Manifest,
    file_sha256,
    parse_manifest,
    table_missing,
)
from packages.domain.model_export.records import Record
from packages.messaging import PermanentError
from packages.storage.keys import model_export_pack_object
from packages.storage.port import ObjectStorage, read_all_capped

__all__ = ["Pack", "fetch_files", "load_pack", "prune_cache"]


@dataclass
class Pack:
    """Gói đã nạp: manifest, thư mục cache của phiên bản, bảng cho `build_plan`, bản ghi bảng thiếu."""

    manifest: Manifest
    root: Path
    tables: dict[str, Any] = field(default_factory=dict)
    records: list[Record] = field(default_factory=list)


def _write_part(part: Path, chunks: list[bytes]) -> None:
    """Ghi nối các khúc vào tệp tạm (chạy trong luồng phụ)."""
    with part.open("ab") as handle:
        handle.writelines(chunks)


async def _fetch(storage: ObjectStorage, key: str, dest: Path) -> bool:
    """Tải `key` về `dest` qua tệp tạm riêng của tiến trình; `False` khi object không có; lỗi giữa chừng → bỏ tạm."""
    if await storage.stat(key) is None:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{os.getpid()}.part")
    part.unlink(missing_ok=True)
    try:
        async for chunk in storage.open_read(key):
            await asyncio.to_thread(_write_part, part, [chunk])
        part.touch()
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return True


async def _cached(storage: ObjectStorage, pack: Pack, rel: str) -> bool:
    """Tệp `rel` có trong cache và đúng sha256 của manifest (tải khi chưa có/sai); `False` nếu không lấy được."""
    expected = pack.manifest.files.get(rel)
    if expected is None:
        return False
    try:  # dựng khoá trước khi chạm hệ tệp: khoá hợp lệ ⇒ đường là các đoạn thường, nằm trong `pack.root`
        key = model_export_pack_object(pack.manifest.version, rel)
    except ValueError:  # ký tự khoá kho không nhận (vd `\`) — manifest liệt kê nhưng không thể có trong kho
        return False
    path = pack.root / rel
    if path.is_file() and await asyncio.to_thread(file_sha256, path) == expected:
        return True
    if not await _fetch(storage, key, path):
        return False
    if await asyncio.to_thread(file_sha256, path) != expected:
        path.unlink()
        return False
    return True


async def _read_manifest(storage: ObjectStorage, version: str) -> Manifest:
    """Manifest của gói `version` từ kho; không có, sai dạng hay khác phiên bản → `MODEL_EXPORT_PACK_MISSING`."""
    missing = PermanentError(MODEL_EXPORT_PACK_MISSING)
    try:
        key = model_export_pack_object(version, MANIFEST)
    except ValueError:
        raise missing from None
    data = await read_all_capped(
        storage, key, max_bytes=MANIFEST_MAX_BYTES, too_large=lambda: missing, on_missing=lambda: missing
    )
    try:
        manifest = parse_manifest(data)
    except ValueError:
        raise missing from None
    if manifest.version != version:
        raise missing
    return manifest


def _read_table(path: Path) -> object:
    """Bảng JSON trong cache; không đọc/parse được → `None` (chạy trong luồng phụ)."""
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


async def load_pack(storage: ObjectStorage, version: str, cache_dir: Path) -> Pack:
    """Manifest + các bảng `PACK_TABLES` của gói `version` (bảng vào cache, kiểm sha256)."""
    pack = Pack(manifest=await _read_manifest(storage, version), root=cache_dir / version)
    for key, name in PACK_TABLES.items():
        table = await asyncio.to_thread(_read_table, pack.root / name) if await _cached(storage, pack, name) else None
        if not isinstance(table, dict):
            pack.records.append(table_missing(version, name))
        pack.tables[key] = table if isinstance(table, dict) else {}
    return pack


async def fetch_files(storage: ObjectStorage, pack: Pack, rels: Iterable[str]) -> list[str]:
    """Đưa từng tệp vào cache; trả các tệp không lấy được (sắp tăng) để ghi log."""
    return sorted([rel for rel in set(rels) if not await _cached(storage, pack, rel)])


def _dir_bytes(root: Path) -> int:
    """Tổng cỡ tệp đã xong trong `root`, bỏ `.part` đang tải dở. Chịu được worker khác xoá/thay giữa lúc duyệt:
    `os.walk` bỏ qua thư mục biến mất (hai worker cùng `prune` một phiên bản cũ), `os.stat` hỏng → bỏ tệp đó."""
    total = 0
    for folder, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".part"):
                with contextlib.suppress(FileNotFoundError):
                    total += os.stat(os.path.join(folder, name)).st_size
    return total


def prune_cache(cache_dir: Path, keep: str, max_bytes: int) -> None:
    """Cache vượt `max_bytes` → xoá thư mục các phiên bản khác `keep` (không LRU từng tệp: gói ít khi đổi phiên bản)."""
    if not cache_dir.is_dir():
        return
    sizes = {p: _dir_bytes(p) for p in cache_dir.iterdir() if p.is_dir()}
    if sum(sizes.values()) <= max_bytes:
        return
    for path in sizes:
        if path.name != keep:
            with contextlib.suppress(OSError):
                shutil.rmtree(path)
