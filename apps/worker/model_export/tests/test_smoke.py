"""Test khói của task thật: `run_model_export` → `open_worker_storage` → `_on_failed` → `runner()` (BE-00 §7).

Khuôn `apps/worker/lighting_bake/tests/test_smoke.py`: biến môi trường của tiến trình trỏ sang DB test và kho local
trong `tmp_path`; ảnh chụp trỏ tới gói không có trong kho nên lượt hỏng `MODEL_EXPORT_PACK_MISSING` trước Blender.
"""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from packages.core.settings import reset_settings_cache
from packages.db.engine import create_engine, create_sessionmaker
from packages.db.models.model_export import ModelExportRow
from packages.db.settings import get_database_settings, reset_database_settings_cache
from packages.messaging.payloads.model_export import MODEL_EXPORT_SNAPSHOT, MODEL_EXPORT_TASK
from packages.storage.keys import model_export_object, model_export_prefix
from packages.storage.local import LocalDiskStorage
from packages.storage.settings import reset_storage_settings_cache
from packages.testing.factories.auth import make_user
from packages.testing.factories.model_export import make_model_export
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.clock import FakeClock

SNAPSHOT = json.dumps({"schemaVersion": 1, "floors": [], "versions": {"pack": "pack-absent"}}).encode()


@pytest.fixture
def process_env(db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Môi trường của tiến trình worker: DB test, kho local `tmp_path/objects`, cache gói `tmp_path/packs`."""
    root = tmp_path / "objects"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_LOCAL_ROOT", str(root))
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://appback.test")
    monkeypatch.setenv("SECRET_KEY", "fixture-secret-for-model-export-01")
    monkeypatch.setenv("MODEL_EXPORT_PACK_CACHE_DIR", str(tmp_path / "packs"))
    caches = (reset_settings_cache, reset_database_settings_cache, reset_storage_settings_cache)
    for reset in caches:
        reset()
    yield root
    for reset in caches:
        reset()


async def _seed(root: Path) -> tuple[str, str]:
    """Dự án + lượt `queued` + `snapshot.json` trong DB/kho của tiến trình; trả `(project_id, export_id)`."""
    maker = create_sessionmaker(create_engine(get_database_settings()))
    try:
        async with maker() as db:
            project = await make_project(db, owner=await make_user(db, password=None))
            await db.commit()
            row = await make_model_export(db, project_id=project.id)
            project_id, export_id = project.id, row.id
    finally:
        await maker.kw["bind"].dispose()
    storage = LocalDiskStorage(root, FakeClock(datetime.now(UTC)), None)
    key = model_export_object(project_id, export_id, MODEL_EXPORT_SNAPSHOT)
    await storage.put(key, SNAPSHOT, content_type="application/json", max_bytes=len(SNAPSHOT) + 1)
    return project_id, export_id


async def _status(export_id: str) -> tuple[str, str | None]:
    """`(status, failure_code)` đọc lại từ DB của tiến trình."""
    maker = create_sessionmaker(create_engine(get_database_settings()))
    try:
        async with maker() as db:
            stmt = select(ModelExportRow.status, ModelExportRow.failure_code).where(ModelExportRow.id == export_id)
            status, code = (await db.execute(stmt)).one()
            return str(status), None if code is None else str(code)
    finally:
        await maker.kw["bind"].dispose()


@pytest.mark.usefixtures("messaging_env")
def test_run_model_export_smoke(celery_test_app: object, process_env: Path) -> None:
    """Gói vắng → `MODEL_EXPORT_PACK_MISSING`, `on_failed` chốt `failed` và xoá tiền tố trên vòng dùng chung."""
    project_id, export_id = asyncio.run(_seed(process_env))

    result = celery_test_app.tasks[MODEL_EXPORT_TASK].apply(  # type: ignore[attr-defined]  # `tasks` là mapping động
        args=({"schema_version": 1, "export_id": export_id},)
    )
    reset_database_settings_cache()

    assert result.successful()
    assert asyncio.run(_status(export_id)) == ("failed", "MODEL_EXPORT_PACK_MISSING")
    prefix = process_env / model_export_prefix(project_id, export_id)
    assert not prefix.exists() or not any(prefix.iterdir())
