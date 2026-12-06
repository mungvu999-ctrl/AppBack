"""Tải gói vật liệu/mẫu về cache: `load_pack`, `fetch_files`, `prune_cache` trên kho đĩa thật."""

import hashlib
import json
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any, Final, cast

import pytest

from apps.api.model_export.state import MODEL_EXPORT_PACK_MISSING
from apps.worker.model_export import pack as pack_module
from apps.worker.model_export.pack import Pack, fetch_files, load_pack, prune_cache
from packages.domain.model_export.pack import MANIFEST
from packages.messaging import PermanentError
from packages.storage.keys import model_export_pack_object
from packages.storage.local import LocalDiskStorage
from packages.storage.port import ObjectStorage

VERSION: Final = "pack-t1"
TABLES: Final = {
    "materials.json": b'{"oak": {}}',
    "scene-materials.json": b"{}",
    "models.json": b'{"chair": {}}',
    "furniture-defaults.json": b"{}",
    "editor-defaults.json": b"{}",
}
FILES: Final = {**TABLES, "textures/oak.jpg": b"jpeg", "models/chair.glb": b"glb"}


def _sha(data: bytes) -> str:
    """sha256 hex của `data`."""
    return hashlib.sha256(data).hexdigest()


async def _put(storage: ObjectStorage, rel: str, data: bytes, version: str = VERSION) -> None:
    """Ghi một tệp của gói vào kho."""
    await storage.put(
        model_export_pack_object(version, rel), data, content_type="application/octet-stream", max_bytes=1 << 20
    )


async def _seed(
    storage: ObjectStorage,
    stored: Mapping[str, bytes] = FILES,
    listed: Mapping[str, str] | None = None,
    manifest: dict[str, Any] | None = None,
) -> None:
    """Ghi `stored` vào kho; manifest liệt kê `listed` (mặc định: sha thật của `stored`), ghi đè bằng `manifest`."""
    for rel, data in stored.items():
        await _put(storage, rel, data)
    files = {rel: _sha(data) for rel, data in stored.items()} if listed is None else dict(listed)
    await _put(storage, MANIFEST, json.dumps({"version": VERSION, "files": files, **(manifest or {})}).encode())


async def test_load_pack__ok(local_storage: LocalDiskStorage, tmp_path: Path) -> None:
    """Đủ bảng → bảng đã đọc, không bản ghi; bảng nằm trong cache theo phiên bản."""
    await _seed(local_storage)

    pack = await load_pack(local_storage, VERSION, tmp_path / "cache")

    assert pack.tables["materials"] == {"oak": {}}
    assert pack.tables["models"] == {"chair": {}}
    assert pack.records == []
    assert (tmp_path / "cache" / VERSION / "models.json").read_bytes() == TABLES["models.json"]


async def test_load_pack__bad_tables_recorded(local_storage: LocalDiskStorage, tmp_path: Path) -> None:
    """Bảng vắng trong kho, sai sha, không phải JSON hay không phải object → bảng rỗng + bản ghi major mỗi bảng."""
    stored = {**TABLES, "scene-materials.json": b"{", "furniture-defaults.json": b"[]"}
    del stored["models.json"]
    listed = {rel: _sha(data) for rel, data in stored.items()} | {"models.json": "0" * 64, "materials.json": "1" * 64}

    await _seed(local_storage, stored, listed)

    pack = await load_pack(local_storage, VERSION, tmp_path)

    bad = ["materials.json", "scene-materials.json", "models.json", "furniture-defaults.json"]
    assert [r.id for r in pack.records] == bad
    assert {k: v for k, v in pack.tables.items() if v} == {}
    assert not (tmp_path / VERSION / "materials.json").exists()  # sai sha → xoá khỏi cache


@pytest.mark.parametrize(
    ("version", "manifest"),
    [
        ("", None),
        ("a/b", None),
        ("other", None),
        (VERSION, {"files": []}),
        (VERSION, {"version": "pack-t2"}),
    ],
)
async def test_load_pack__manifest_missing(
    local_storage: LocalDiskStorage, tmp_path: Path, version: str, manifest: dict[str, Any] | None
) -> None:
    """Phiên bản rỗng/sai mẫu khoá, manifest không có, sai dạng hay khác phiên bản → `MODEL_EXPORT_PACK_MISSING`."""
    await _seed(local_storage, manifest=manifest)

    with pytest.raises(PermanentError, match=MODEL_EXPORT_PACK_MISSING):
        await load_pack(local_storage, version, tmp_path)


async def test_load_pack__manifest_too_large(
    local_storage: LocalDiskStorage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Manifest vượt trần đọc → `MODEL_EXPORT_PACK_MISSING` (không đọc cả object vào bộ nhớ)."""
    await _seed(local_storage)
    monkeypatch.setattr(pack_module, "MANIFEST_MAX_BYTES", 8)

    with pytest.raises(PermanentError, match=MODEL_EXPORT_PACK_MISSING):
        await load_pack(local_storage, VERSION, tmp_path)


async def test_fetch_files__only_good_files_cached(local_storage: LocalDiskStorage, tmp_path: Path) -> None:
    """Tệp đúng sha vào cache; vắng trong kho, ngoài manifest, sai sha hay khoá kho không nhận → trả lại để ghi log."""
    listed = {rel: _sha(data) for rel, data in FILES.items()}
    listed |= {"textures/gone.jpg": "2" * 64, "textures/bad.jpg": "3" * 64, "textures\\win.jpg": "4" * 64}
    await _seed(local_storage, {**FILES, "textures/bad.jpg": b"bad"}, listed)
    pack = await load_pack(local_storage, VERSION, tmp_path)
    rels = [
        "textures/oak.jpg",
        "models/chair.glb",
        "textures/gone.jpg",
        "textures/bad.jpg",
        "x.jpg",
        "textures\\win.jpg",
    ]

    missing = await fetch_files(local_storage, pack, [*rels, "textures/oak.jpg"])

    assert missing == ["textures/bad.jpg", "textures/gone.jpg", "textures\\win.jpg", "x.jpg"]
    assert (tmp_path / VERSION / "models" / "chair.glb").read_bytes() == b"glb"
    assert not (tmp_path / VERSION / "textures" / "bad.jpg").exists()


class _NoStorage:
    """Kho mà mọi lần gọi đều là lỗi của test: chứng minh lần sau trúng cache."""

    async def stat(self, key: str) -> object:
        """Không được gọi."""
        raise AssertionError(key)


async def test_fetch_files__cache_hit(local_storage: LocalDiskStorage, tmp_path: Path) -> None:
    """Tệp đã có trong cache và đúng sha → không chạm kho."""
    await _seed(local_storage)
    pack = await load_pack(local_storage, VERSION, tmp_path)
    assert await fetch_files(local_storage, pack, ["models/chair.glb"]) == []

    assert await fetch_files(cast(ObjectStorage, _NoStorage()), pack, ["models/chair.glb"]) == []


class _CutStorage(_NoStorage):
    """Kho đứt kết nối giữa lúc đọc."""

    async def stat(self, key: str) -> object:
        """Object luôn có."""
        return object()

    async def open_read(self, key: str) -> AsyncIterator[bytes]:
        """Một khúc rồi lỗi mạng."""
        yield b"half"
        raise OSError("đứt")


async def test_fetch_files__cut_leaves_no_part(local_storage: LocalDiskStorage, tmp_path: Path) -> None:
    """Đứt giữa lúc tải → lỗi lan ra (hàng đợi thử lại), không còn tệp tạm hay tệp dở trong cache."""
    await _seed(local_storage)
    pack: Pack = await load_pack(local_storage, VERSION, tmp_path)

    with pytest.raises(OSError, match="đứt"):
        await fetch_files(cast(ObjectStorage, _CutStorage()), pack, ["models/chair.glb"])

    assert list((tmp_path / VERSION / "models").iterdir()) == []


def test_prune_cache__drops_other_versions_over_cap(tmp_path: Path) -> None:
    """Dưới trần giữ nguyên (không tính `.part` dở, tệp biến mất); vượt trần xoá mọi phiên bản trừ `keep`; thư mục
    cache chưa có → không làm gì."""
    prune_cache(tmp_path / "none", "cur", 1)
    for version, size in (("cur", 10), ("old", 10)):
        (tmp_path / version).mkdir()
        (tmp_path / version / "f").write_bytes(b"x" * size)
    (tmp_path / "stray.part").write_bytes(b"x")
    (tmp_path / "cur" / "big.jpg.123.part").write_bytes(b"x" * 1000)  # tải dở của worker khác: không tính
    (tmp_path / "cur" / "gone").symlink_to(tmp_path / "missing")  # `os.stat` ném như tệp bị xoá giữa chừng

    prune_cache(tmp_path, "cur", 100)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cur", "old", "stray.part"]

    prune_cache(tmp_path, "cur", 15)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cur", "stray.part"]
