"""Lịch `sweep_model_exports` trên Postgres, Redis và kho local thật."""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Final

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.lighting_bake.tests._helpers import bake_broker as bake_broker
from apps.api.model_export.jobs import run_model_export_sweep, sweep_model_exports
from apps.api.model_export.settings import reset_model_export_settings_cache
from apps.api.model_export.state import MODEL_EXPORT_STALLED
from packages.core.clock import SystemClock
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.settings import reset_settings_cache
from packages.db.engine import create_engine, create_sessionmaker
from packages.db.settings import get_database_settings, reset_database_settings_cache
from packages.messaging.redis import SyncRedis
from packages.storage.keys import model_export_object, model_export_prefix
from packages.storage.local import LocalDiskStorage
from packages.storage.settings import reset_storage_settings_cache
from packages.testing.factories.auth import make_user
from packages.testing.factories.model_export import make_model_export
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.messaging import queued_payloads

CLOCK: Final = SystemClock()


async def _project_id(db: AsyncSession) -> str:
    """Dự án mới đã commit."""
    project = await make_project(db, owner=await make_user(db, password=None))
    await db.commit()
    return project.id


async def _row(db: AsyncSession, export_id: str) -> tuple[str, str | None, int | None]:
    """(status, failure_code, glb_bytes) đọc lại từ DB."""
    sql = text("SELECT status, failure_code, glb_bytes FROM model_exports WHERE id = :id")
    row = (await db.execute(sql, {"id": export_id})).one()
    return row.status, row.failure_code, row.glb_bytes


async def _put(storage: LocalDiskStorage, project_id: str, export_id: str, name: str) -> None:
    """Một object nhỏ dưới tiền tố của lượt."""
    await storage.put(model_export_object(project_id, export_id, name), b"x", content_type="text/plain", max_bytes=1)


async def _objects(storage: LocalDiskStorage, project_id: str, export_id: str) -> list[str]:
    """Khoá object còn dưới tiền tố của lượt."""
    return [info.key async for info in storage.list_prefix(model_export_prefix(project_id, export_id))]


async def test_sweep_model_exports__J06(
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    bake_broker: SyncRedis,
) -> None:
    """Chốt lượt kẹt (`running` nhận lần cuối > 15 phút, `queued` > 2 giờ) và xoá object của nó — lượt `running` tạo
    lâu mà vừa được nhận lại thì không; gửi lại lượt `queued` im > 10 phút; dọn object bản `done` ngoài 5 bản mới nhất
    mỗi dự án, kể cả bản `blocked`.

    Lượt quét thứ hai không chốt, gửi hay dọn lặp (`updated_at` đã đẩy, `report_summary.pruned`).
    """
    p = await _project_id(db_session)
    now = CLOCK.now()
    stuck = await make_model_export(db_session, project_id=p, status="running", created_at=now - timedelta(hours=1))
    reclaimed = await make_model_export(
        db_session, project_id=p, status="running", created_at=now - timedelta(hours=1), started_at=now
    )
    old_queued = await make_model_export(db_session, project_id=p, created_at=now - timedelta(hours=3))
    await _put(local_storage, p, stuck.id, "snapshot.json")
    done = [
        await make_model_export(
            db_session,
            project_id=p,
            status="done",
            quality="blocked" if i == 0 else "ready",
            glb_bytes=None if i == 0 else 1,
            report_summary={"counts": {}},
            created_at=now - timedelta(minutes=30 - i),
        )
        for i in range(7)
    ]
    for row in done[:3]:
        await _put(local_storage, p, row.id, "report.json")
    other = await _project_id(db_session)
    idle = await make_model_export(db_session, project_id=other, created_at=now - timedelta(minutes=20))
    fresh = await make_model_export(db_session, project_id=other, created_at=now - timedelta(minutes=5))

    result = await run_model_export_sweep(db_sessionmaker, local_storage, CLOCK)
    again = await run_model_export_sweep(db_sessionmaker, local_storage, CLOCK)

    assert (result.failed, result.resent, result.pruned) == (2, 1, 2)
    assert (again.failed, again.resent, again.pruned) == (0, 0, 0)
    assert [q["export_id"] for q in queued_payloads(bake_broker, "bake")] == [idle.id]
    for row in (stuck, old_queued):
        assert await _row(db_session, row.id) == ("failed", MODEL_EXPORT_STALLED, None)
    assert (await _row(db_session, idle.id))[0] == (await _row(db_session, fresh.id))[0] == "queued"
    assert (await _row(db_session, reclaimed.id))[0] == "running"  # tạo lâu nhưng vừa được nhận lại: không kẹt
    assert await _objects(local_storage, p, stuck.id) == []
    assert await _objects(local_storage, p, done[0].id) == []
    assert await _objects(local_storage, p, done[1].id) == []
    assert await _objects(local_storage, p, done[2].id) != []
    assert await _row(db_session, done[1].id) == ("done", None, None)
    assert await _row(db_session, done[2].id) == ("done", None, 1)


async def test_sweep_model_exports__superseded_snapshot(
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    messaging_env: None,
) -> None:
    """Lượt bị thay khi còn `queued` để lại `snapshot.json`: quét dọn sau trần `running`, một lần; lượt vừa bị thay
    chưa dọn (worker của nó có thể còn đọc)."""
    p = await _project_id(db_session)
    an_hour_ago = CLOCK.now() - timedelta(hours=1)
    old = await make_model_export(db_session, project_id=p, status="superseded", created_at=an_hour_ago)
    fresh = await make_model_export(db_session, project_id=p, status="superseded")
    for row in (old, fresh):
        await _put(local_storage, p, row.id, "snapshot.json")

    result = await run_model_export_sweep(db_sessionmaker, local_storage, CLOCK)
    again = await run_model_export_sweep(db_sessionmaker, local_storage, CLOCK)

    assert (result.pruned, again.pruned) == (1, 0)
    assert await _objects(local_storage, p, old.id) == []
    assert await _objects(local_storage, p, fresh.id) != []
    assert (await _row(db_session, old.id))[0] == "superseded"


async def test_sweep_model_exports__delete_fails(
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    local_storage: LocalDiskStorage,
    messaging_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Kho hỏng khi xoá tiền tố của một lượt → ghi log, vẫn xoá object của các lượt khác; lượt quét không hỏng."""
    p = await _project_id(db_session)
    an_hour_ago = CLOCK.now() - timedelta(hours=1)
    rows = [await make_model_export(db_session, project_id=p, status="running", created_at=an_hour_ago) for _ in "ab"]
    for row in rows:
        await _put(local_storage, p, row.id, "snapshot.json")
    real_delete = local_storage.delete_prefix
    bad = model_export_prefix(p, rows[0].id)

    async def flaky_delete(prefix: str) -> None:
        """Kho chết đúng lúc xoá tiền tố của lượt đầu."""
        if prefix == bad:
            raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
        await real_delete(prefix)

    monkeypatch.setattr(local_storage, "delete_prefix", flaky_delete)
    result = await run_model_export_sweep(db_sessionmaker, local_storage, CLOCK)

    assert result.failed == 2
    assert await _objects(local_storage, p, rows[0].id) != []
    assert await _objects(local_storage, p, rows[1].id) == []
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"].count("model_export_delete_failed") == 1


@pytest.fixture
def process_env(db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, storage_env: None) -> Iterator[None]:
    """Môi trường của tiến trình beat: DB test riêng, kho local `tmp_path` (như test khói LB-01)."""
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_LOCAL_ROOT", str(tmp_path / "objects"))
    caches = (
        reset_settings_cache,
        reset_database_settings_cache,
        reset_model_export_settings_cache,
        reset_storage_settings_cache,
    )
    for reset in caches:
        reset()
    yield
    for reset in caches:
        reset()


async def _seed_old_queued() -> str:
    """Một lượt `queued` tạo 20 phút trước, ghi vào DB của môi trường tiến trình; trả id."""
    engine = create_engine(get_database_settings())
    try:
        async with create_sessionmaker(engine)() as db:
            row = await make_model_export(
                db, project_id=await _project_id(db), created_at=CLOCK.now() - timedelta(minutes=20)
            )
            return row.id
    finally:
        await engine.dispose()


@pytest.mark.usefixtures("process_env", "celery_test_app")
def test_sweep_model_exports__J01(bake_broker: SyncRedis) -> None:
    """Hàm lịch thật (đồng bộ, như test khói LB-01): lượt `queued` im được gửi lại lên hàng `bake`."""
    export_id = asyncio.run(_seed_old_queued())

    sweep_model_exports()
    reset_database_settings_cache()

    assert export_id in [q["export_id"] for q in queued_payloads(bake_broker, "bake")]
