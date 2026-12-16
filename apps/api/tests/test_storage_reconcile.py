"""Đối soát khoá CSDL với kho (K-62): thiếu, mồ côi, dẫn xuất, `--strict`. Postgres và kho local đều thật."""

import asyncio
import json

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api import storage_reconcile
from apps.api.storage_reconcile import check_column, reconcile, scan_orphans
from packages.core.clock import SystemClock
from packages.core.ids import new_id
from packages.db.models.library import LibraryItemRow
from packages.storage.keys import library_object, model_export_object, run_artifact
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.library import make_library_item

OCTET = "application/octet-stream"


async def _put(storage: LocalDiskStorage, key: str) -> None:
    """Một object nhỏ tại `key`."""
    await storage.put(key, b"x", content_type=OCTET, max_bytes=1)


async def test_check_column_counts_missing_keys(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """Hai mục đủ tệp và một mục mất `model.glb`: `total=3`, `thiếu=1`, mẫu là khoá của mục mất."""
    await make_library_item(db_session, local_storage, id="lib-keep-a")
    await make_library_item(db_session, local_storage, id="lib-keep-b")
    await make_library_item(db_session, local_storage, id="lib-lost")
    await local_storage.delete(library_object("lib-lost", "model.glb"))

    report = await check_column(db_sessionmaker, local_storage, LibraryItemRow.model_key)

    assert (report.table, report.column) == ("library_items", "model_key")
    assert (report.total, report.missing) == (3, 1)
    assert report.sample == [library_object("lib-lost", "model.glb")]


async def test_check_column_limit_and_empty(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """Bảng rỗng → 0/0; `limit=1` chỉ kiểm một khoá; `limit=0` không kiểm gì."""
    empty = await check_column(db_sessionmaker, local_storage, LibraryItemRow.model_key)
    assert (empty.total, empty.missing) == (0, 0)
    await make_library_item(db_session, local_storage, id="lib-one")
    await make_library_item(db_session, local_storage, id="lib-two")

    assert (await check_column(db_sessionmaker, local_storage, LibraryItemRow.model_key, limit=1)).total == 1
    assert (await check_column(db_sessionmaker, local_storage, LibraryItemRow.model_key, limit=0)).total == 0


async def test_malformed_key_counts_as_missing(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """Khoá sai mẫu (`..`) làm `check_key` ném `ValueError`: tính là thiếu, không làm công cụ sập."""
    row = await make_library_item(db_session, local_storage, id="lib-bad", published=False)
    row.model_key = "library/../escape.glb"
    await db_session.commit()

    report = await check_column(db_sessionmaker, local_storage, LibraryItemRow.model_key)

    assert (report.total, report.missing) == (1, 1)


async def test_scan_orphans_separates_derived_and_referenced(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """Object có cột trỏ tới không tính; `runs/` là dẫn xuất; phần còn lại là mồ côi, kèm mẫu."""
    await make_library_item(db_session, local_storage, id="lib-ref")
    clock = SystemClock()
    project, upload, run = new_id("prj", clock), new_id("upl", clock), new_id("run", clock)
    level = "L-" + new_id("prj", clock).removeprefix("prj_")
    derived = run_artifact(project, level, upload, run, "qualityCheck", "quality.json")
    stray = library_object("lib-stray", "model.glb")
    await _put(local_storage, derived)
    await _put(local_storage, stray)

    report = await scan_orphans(db_sessionmaker, local_storage)

    assert report.derived == 1
    assert report.orphans == 1
    assert report.sample == [stray]
    assert report.scanned == 4  # model.glb + preview.png của lib-ref, stray, derived


async def test_scan_orphans_flushes_batches_and_caps_the_sample(
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nhiều object hơn một lô: vẫn đếm đủ mọi lô, mẫu dừng ở `SAMPLE`; tệp mô hình xuất là dẫn xuất."""
    monkeypatch.setattr(storage_reconcile, "BATCH", 2)
    strays = [library_object(f"lib-{index}", "model.glb") for index in range(storage_reconcile.SAMPLE + 1)]
    clock = SystemClock()
    export = model_export_object(new_id("prj", clock), new_id("mex", clock), "model.glb")
    for key in (*strays, export):
        await _put(local_storage, key)

    report = await scan_orphans(db_sessionmaker, local_storage)

    assert (report.scanned, report.orphans, report.derived) == (len(strays) + 1, len(strays), 1)
    assert len(report.sample) == storage_reconcile.SAMPLE


async def test_scan_orphans_limit_stops_early(
    db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """`limit` chặn số object duyệt dù kho còn nhiều."""
    for name in ("a", "b", "c"):
        await _put(local_storage, library_object(f"lib-{name}", "model.glb"))

    assert (await scan_orphans(db_sessionmaker, local_storage, limit=2)).scanned == 2


async def test_reconcile_report_counts_missing_and_orphans(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession], local_storage: LocalDiskStorage
) -> None:
    """Báo cáo gộp: `missing_total` cộng mọi cột; `orphans` chỉ có khi hỏi."""
    await make_library_item(db_session, local_storage, id="lib-gone")
    await local_storage.delete(library_object("lib-gone", "model.glb"))

    report = await reconcile(db_sessionmaker, local_storage, orphans=True)
    plain = await reconcile(db_sessionmaker, local_storage)

    assert report["missing_total"] == 1
    assert "orphans" in report
    assert "orphans" not in plain


@pytest.mark.parametrize(
    ("argv", "missing", "code"),
    [(["--strict"], 3, 1), (["--strict", "--limit", "5"], 0, 0), ([], 3, 0), (["--orphans"], 0, 0)],
)
async def test_main_exit_code(
    argv: list[str],
    missing: int,
    code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Chỉ `--strict` kèm khoá thiếu mới thoát 1; JSON luôn ra stdout."""

    async def fake_run(limit: int | None, orphans: bool) -> dict[str, object]:
        return {"columns": [], "missing_total": missing, "limit": limit, "orphans_asked": orphans}

    monkeypatch.setattr(storage_reconcile, "_run", fake_run)

    assert await asyncio.to_thread(storage_reconcile.main, argv) == code
    assert json.loads(capsys.readouterr().out)["missing_total"] == missing
