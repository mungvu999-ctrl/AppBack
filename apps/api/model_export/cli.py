"""CLI nạp gói vật liệu/mẫu của bộ xuất GLB vào kho (HOP-DONG-M1 §8).

`python -m apps.api.model_export.cli import-pack <dir>`: đọc `manifest.json` (`parse_manifest`), kiểm sha256 từng tệp
trong `files`, rồi ghi `model-export-packs/{version}/…` — mọi tệp trước, `manifest.json` sau cùng, để worker không bao
giờ thấy manifest của một gói chưa đủ tệp. Sai sha, thiếu tệp, manifest hỏng → không ghi gì, thoát 1.
Phiên bản đã có trong kho với manifest khác → thoát 1 (gói theo phiên bản là bất biến: `pack` nằm trong dấu vân tay của
lượt xuất); manifest trùng hệt → ghi lại (nối tiếp lượt nạp bị cắt). `missing[]` chỉ in ra, gói vẫn nạp.
Sau khi nạp, đặt `MODEL_EXPORT_PACK_VERSION=<version>` cho api/worker.
"""

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Final

from packages.core.errors import AppError
from packages.domain.model_export.pack import MANIFEST, MANIFEST_MAX_BYTES, Manifest, file_sha256, parse_manifest
from packages.storage.keys import model_export_pack_object
from packages.storage.port import CHUNK_SIZE, ObjectStorage, read_all_capped
from packages.storage.settings import open_worker_storage

EXIT_OK: Final = 0
EXIT_FAIL: Final = 1
PACK_MAX_FILE_BYTES: Final = 512 * 1024 * 1024
"""Trần mỗi tệp của gói (mẫu GLB lớn nhất ~60 MB)."""


def verify_pack(root: Path) -> tuple[Manifest, bytes]:
    """`(manifest, bytes của manifest)` khi mọi tệp trong `files` có mặt, trong trần cỡ và đúng sha256; sai →
    `ValueError`.

    Manifest quá `MANIFEST_MAX_BYTES` (worker sẽ không đọc) hay tệp quá `PACK_MAX_FILE_BYTES` bị từ chối ở đây.
    Dựng thử khoá kho của mọi tệp trước (phiên bản không là một đoạn, đường có `\\` hay ký tự lạ → `ValueError`), để
    lượt ghi không dừng giữa chừng.
    """
    data = (root / MANIFEST).read_bytes()
    if len(data) > MANIFEST_MAX_BYTES:
        raise ValueError(f"manifest lớn hơn {MANIFEST_MAX_BYTES} byte")
    manifest = parse_manifest(data)
    for rel in [MANIFEST, *manifest.files]:
        model_export_pack_object(manifest.version, rel)
    big = [
        rel for rel in manifest.files if (root / rel).is_file() and (root / rel).stat().st_size > PACK_MAX_FILE_BYTES
    ]
    if big:
        raise ValueError(f"tệp lớn hơn {PACK_MAX_FILE_BYTES} byte: {', '.join(sorted(big))}")
    bad = [rel for rel, sha in manifest.files.items() if not (root / rel).is_file() or file_sha256(root / rel) != sha]
    if bad:
        raise ValueError(f"tệp sai sha256 hoặc thiếu: {', '.join(sorted(bad))}")
    return manifest, data


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    """Đọc tệp theo khúc `CHUNK_SIZE` trong luồng phụ, để `put` không giữ cả tệp trong bộ nhớ."""
    with path.open("rb") as handle:
        while chunk := await asyncio.to_thread(handle.read, CHUNK_SIZE):
            yield chunk


async def _check_version_free(storage: ObjectStorage, key: str, data: bytes) -> None:
    """Kho đã có manifest khác ở cùng phiên bản → `ValueError`; chưa có hay trùng hệt → qua."""
    if await storage.stat(key) is None:
        return
    current = await read_all_capped(
        storage, key, max_bytes=len(data), too_large=lambda: ValueError("manifest trong kho khác gói đang nạp")
    )
    if current != data:
        raise ValueError("phiên bản đã có trong kho với manifest khác; nâng version của gói")


async def import_pack(root: Path, storage: ObjectStorage) -> Manifest:
    """Kiểm gói rồi ghi mọi tệp, manifest sau cùng; trả manifest đã nạp."""
    manifest, data = verify_pack(root)
    manifest_key = model_export_pack_object(manifest.version, MANIFEST)
    await _check_version_free(storage, manifest_key, data)
    for rel in sorted(manifest.files):
        await storage.put(
            model_export_pack_object(manifest.version, rel),
            _chunks(root / rel),
            content_type="application/octet-stream",
            max_bytes=PACK_MAX_FILE_BYTES,
        )
    await storage.put(manifest_key, data, content_type="application/json", max_bytes=MANIFEST_MAX_BYTES)
    return manifest


def main(argv: list[str] | None = None) -> int:
    """Điểm vào CLI: kết quả ra stdout, lỗi và mục thiếu ra stderr; trả mã thoát."""
    parser = argparse.ArgumentParser(prog="python -m apps.api.model_export.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import-pack", help="kiểm sha256 rồi nạp gói vật liệu/mẫu vào kho").add_argument("dir", type=Path)
    args = parser.parse_args(argv)
    try:
        manifest = asyncio.run(import_pack(args.dir, open_worker_storage()))
    except (ValueError, OSError, AppError) as exc:  # AppError: kho không với tới / từ chối ghi
        sys.stderr.write(f"nạp gói thất bại: {exc}\n")
        return EXIT_FAIL
    if manifest.missing:
        sys.stderr.write(f"gói thiếu {len(manifest.missing)} mục: {', '.join(manifest.missing)}\n")
    sys.stdout.write(f"đã nạp gói {manifest.version}; đặt MODEL_EXPORT_PACK_VERSION={manifest.version}\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
