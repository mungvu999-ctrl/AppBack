"""`python -m apps.api.storage_reconcile`: đối soát khoá object trong CSDL với kho (K-62), chỉ đọc.

Với mỗi cột khoá (`KEY_COLUMNS`) gọi `storage.stat` theo lô, in JSON `{bảng, cột, tổng, thiếu, mẫu}`;
`--orphans` thêm số object trong kho mà không cột nào trỏ tới (`list_prefix`). Không ghi, không xoá:
dùng sau `restore.sh` trong drill hoặc để biết một stack dev còn đủ tệp không. Mã thoát 1 khi
`--strict` và có khoá thiếu. `design_concepts.input_key` không nằm trong danh sách: đó là băm đầu vào,
không phải khoá object.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Final

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

from packages.core.clock import SystemClock
from packages.db.engine import create_engine, create_sessionmaker, session_scope
from packages.db.models.admin_ml_registry import ModelVersionRow
from packages.db.models.auth import User
from packages.db.models.drawing_sets import DrawingSetFileChunkRow, DrawingSetFileRow
from packages.db.models.drawings import DrawingRow, UploadChunkRow, UploadRow
from packages.db.models.library import LibraryItemRow
from packages.db.models.spatial import FloorDocumentRow
from packages.db.settings import get_database_settings
from packages.storage.port import ObjectStorage

EXIT_OK: Final = 0
EXIT_MISSING: Final = 1
BATCH: Final = 200
SAMPLE: Final = 5
ORPHAN_PREFIXES: Final = ("projects/", "library/", "ml/models/")
DERIVED_MARKERS: Final = ("/runs/", "/lighting-bakes/", "/readings/", "/model-exports/")
"""Object dẫn xuất (đầu ra pipeline, bake, đọc bản vẽ, mô hình xuất): không cột khoá nào trỏ tới theo thiết kế."""

KeyColumn = InstrumentedAttribute[str | None]

KEY_COLUMNS: Final[tuple[KeyColumn, ...]] = (
    UploadRow.original_key,
    UploadChunkRow.object_key,
    DrawingRow.page_key,
    FloorDocumentRow.scale_page_key,
    DrawingSetFileRow.original_key,
    DrawingSetFileChunkRow.object_key,
    LibraryItemRow.model_key,
    LibraryItemRow.preview_key,
    ModelVersionRow.weights_key,
    User.avatar_key,
)


@dataclass(slots=True)
class ColumnReport:
    """Kết quả một cột khoá: số khoá khác nhau đã kiểm, số thiếu trong kho và vài khoá thiếu."""

    table: str
    column: str
    total: int = 0
    missing: int = 0
    sample: list[str] = field(default_factory=list)


@dataclass(slots=True)
class OrphanReport:
    """Object trong kho không cột nào trỏ tới (`orphans`), object dẫn xuất (`derived`) và vài khoá mồ côi."""

    scanned: int = 0
    orphans: int = 0
    derived: int = 0
    sample: list[str] = field(default_factory=list)


async def _key_pages(
    sessionmaker: async_sessionmaker[AsyncSession], column: KeyColumn, limit: int | None
) -> list[list[str]]:
    """Khoá khác nhau của một cột, chia lô `BATCH` theo thứ tự khoá (keyset, mỗi lô một truy vấn ngắn).

    Giao dịch `READ ONLY`: công cụ này không được ghi dù có lỗi mã. `limit` cắt số khoá (bucket lớn).
    """
    pages: list[list[str]] = []
    last = ""
    taken = 0
    while limit is None or taken < limit:
        size = BATCH if limit is None else min(BATCH, limit - taken)
        async with session_scope(sessionmaker) as session:
            await session.execute(text("SET TRANSACTION READ ONLY"))
            query = select(column).where(column > last).distinct().order_by(column).limit(size)
            keys = [key for key in (await session.scalars(query)).all() if key is not None]
        if not keys:
            break
        pages.append(keys)
        taken += len(keys)
        last = keys[-1]
    return pages


async def _is_missing(storage: ObjectStorage, key: str) -> bool:
    """Khoá không có trong kho; khoá sai mẫu (`ValueError` của `check_key`) cũng tính là thiếu."""
    try:
        return await storage.stat(key) is None
    except ValueError:
        return True


async def check_column(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    column: KeyColumn,
    *,
    limit: int | None = None,
) -> ColumnReport:
    """`stat` mọi khoá của `column` (song song trong lô) và đếm khoá thiếu."""
    report = ColumnReport(column.class_.__tablename__, column.key)
    for page in await _key_pages(sessionmaker, column, limit):
        gone = await asyncio.gather(*(_is_missing(storage, key) for key in page))
        report.total += len(page)
        absent = [key for key, flag in zip(page, gone, strict=True) if flag]
        report.missing += len(absent)
        report.sample.extend(absent[: SAMPLE - len(report.sample)])
    return report


async def _referenced(session: AsyncSession, keys: Sequence[str]) -> set[str]:
    """Trong `keys`, những khoá được ít nhất một cột khoá trỏ tới (mỗi cột một truy vấn `IN`)."""
    found: set[str] = set()
    for column in KEY_COLUMNS:
        found.update(key for key in (await session.scalars(select(column).where(column.in_(keys)))).all() if key)
    return found


async def _classify(sessionmaker: async_sessionmaker[AsyncSession], batch: list[str], report: OrphanReport) -> None:
    """Tra CSDL một lượt cho cả lô rồi xếp từng khoá: có cột trỏ tới, dẫn xuất, hay mồ côi."""
    async with session_scope(sessionmaker) as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        known = await _referenced(session, batch)
    for key in batch:
        if key in known:
            continue
        if any(marker in key for marker in DERIVED_MARKERS):
            report.derived += 1
            continue
        report.orphans += 1
        if len(report.sample) < SAMPLE:
            report.sample.append(key)


async def scan_orphans(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, *, limit: int | None = None
) -> OrphanReport:
    """Duyệt `ORPHAN_PREFIXES` trong kho, gom lô `BATCH` rồi phân loại; dừng ở `limit` object."""
    report = OrphanReport()
    batch: list[str] = []
    for prefix in ORPHAN_PREFIXES:
        async for info in storage.list_prefix(prefix):
            if limit is not None and report.scanned >= limit:
                break
            report.scanned += 1
            batch.append(info.key)
            if len(batch) >= BATCH:
                await _classify(sessionmaker, batch, report)
                batch = []
    if batch:
        await _classify(sessionmaker, batch, report)
    return report


async def reconcile(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    *,
    limit: int | None = None,
    orphans: bool = False,
) -> dict[str, object]:
    """Báo cáo đầy đủ: một mục mỗi cột khoá, `missing_total`, cộng mục mồ côi khi `orphans`."""
    columns = [await check_column(sessionmaker, storage, column, limit=limit) for column in KEY_COLUMNS]
    result: dict[str, object] = {
        "columns": [asdict(item) for item in columns],
        "missing_total": sum(item.missing for item in columns),
    }
    if orphans:
        result["orphans"] = asdict(await scan_orphans(sessionmaker, storage, limit=limit))
    return result


def build_parser() -> argparse.ArgumentParser:
    """`--strict`, `--limit N` (khoá mỗi cột và object duyệt tối đa), `--orphans`."""
    parser = argparse.ArgumentParser(prog="python -m apps.api.storage_reconcile")
    parser.add_argument("--strict", action="store_true", help="thoát 1 khi có khoá thiếu")
    parser.add_argument("--limit", type=int, default=None, help="trần số khoá mỗi cột (bucket lớn)")
    parser.add_argument("--orphans", action="store_true", help="đếm object trong kho không cột nào trỏ tới")
    return parser


async def _run(limit: int | None, orphans: bool) -> dict[str, object]:
    """Dựng engine và kho của tiến trình, chạy `reconcile`, luôn đóng engine."""
    from apps.api.library.assets import open_storage

    engine = create_engine(get_database_settings())
    try:
        return await reconcile(create_sessionmaker(engine), open_storage(SystemClock()), limit=limit, orphans=orphans)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """In JSON ra stdout; trả 1 khi `--strict` và có khoá thiếu."""
    args = build_parser().parse_args(argv)
    result = asyncio.run(_run(args.limit, args.orphans))
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    missing = result["missing_total"]
    return EXIT_MISSING if args.strict and isinstance(missing, int) and missing else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
