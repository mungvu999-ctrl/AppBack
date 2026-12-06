"""Task `run_model_export`: J01-J07 trên lõi `compile_model_export` (M1-01).

Chỉ ranh giới tiến trình con (Blender → `fake_blender.py`) và — trừ một ca — `build_plan` (plan cố định, có test
riêng ở miền) là giả; Postgres, kho đĩa, gói trong kho, cache gói, `validate_plan` đều thật.
"""

import asyncio
import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.model_export import state
from apps.worker.model_export import pack as pack_module
from apps.worker.model_export import tasks
from apps.worker.model_export.pack import Pack
from apps.worker.model_export.tasks import compile_model_export, fail_model_export
from apps.worker.model_export.tests.fake_blender import argv_for, glb
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.errors import AppError
from packages.db.engine import session_scope
from packages.domain.model_export.build import build_plan
from packages.domain.model_export.pack import MANIFEST, PACK_TABLES
from packages.messaging import PermanentError
from packages.messaging.payloads.model_export import MODEL_EXPORT_SNAPSHOT
from packages.storage.keys import model_export_object, model_export_pack_object, model_export_prefix
from packages.storage.local import LocalDiskStorage
from packages.testing.fixtures.clock import FakeClock
from packages.testing.fixtures.model_export import QueuedExport, QueueExport

Maker = async_sessionmaker[AsyncSession]
VERSION: Final = "pack-t1"
MIT: Final = "Copyright (c) Pascal\nPermission is hereby granted"
PACK_FILES: Final = {
    **{name: b"{}" for name in PACK_TABLES.values()},
    "textures/oak.jpg": b"\xff\xd8\xff jpeg",
    "models/chair.glb": glb(),
    "LICENSE-PASCAL-MIT.txt": MIT.encode(),
}
LIC: Final = {"license": "CC0", "author": "Tác giả", "source": "nguồn"}
MAT: Final = {
    "label": "Gỗ sồi",
    "editorRef": None,
    "color": [1, 1, 1],
    "roughness": 0.9,
    "metallic": 0.0,
    "transmission": 0.0,
    "sizeM": 1.0,
    "maps": {"base": "textures/oak.jpg", "normal": None, "rough": None},
    "prov": "library",
}


def _rec(kind: str, rid: str, status: str, severity: str) -> dict[str, str]:
    """Một bản ghi sổ dạng dict."""
    return {"level": "L-1", "kind": kind, "id": rid, "status": status, "severity": severity, "reason": ""}


def _plan(records: list[dict[str, str]] | None = None, blender: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Plan hợp lệ (`validate_plan`): một tường, một vật liệu có ảnh và giấy phép, hai đồ dùng chung một mẫu.

    `blender` là bản ghi `fake_blender` trả lại trong `geometry.json` (như bản ghi ảnh/mẫu thiếu của Blender thật).
    """
    furniture = [
        {"name": f"Furniture_F-{i}", "level": "L-1", "model": "models/chair.glb", "at": [0, 0, 0], "props": dict(LIC)}
        for i in (1, 2)
    ]
    wall = {"name": "Wall_W-1", "level": "L-1", "kind": "wall", "rings": [[[0, 0], [1, 0], [0, 1]]], "z0": 0, "z1": 3}
    wall["faceMaterials"] = {"side": "library:oak", "top": "library:oak", "bottom": "library:oak"}
    return {
        "schemaVersion": 1,
        "units": "m",
        "levels": [{"id": "L-1", "name": "Tầng 1", "elevation": 0.0, "height": 3.3, "hidden": False}],
        "materials": {"library:oak": {**MAT, **LIC}},
        "prisms": [wall],
        "cutters": [],
        "assemblies": [],
        "instances": furniture,
        "records": records or [],
        "blenderRecords": blender or [],
        "stamps": {"snapshotSha": "s" * 64, "fingerprint": "f" * 64, "compiler": "m1-01.t", "pack": VERSION},
    }


def _stub(plan: dict[str, Any]) -> Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]:
    """`build` giả trả `plan`, kiểm rằng nó nhận đủ bảng của gói và ảnh chụp đúng phiên bản gói."""

    def build(snapshot: Mapping[str, Any], tables: Mapping[str, Any]) -> dict[str, Any]:
        """Plan cố định."""
        assert set(tables) == set(PACK_TABLES)
        assert snapshot["versions"]["pack"] == VERSION
        return plan

    return build


async def _put(storage: LocalDiskStorage, key: str, data: bytes) -> None:
    """Ghi một object nhỏ."""
    await storage.put(key, data, content_type="application/octet-stream", max_bytes=len(data) + 1)


async def _seed_pack(storage: LocalDiskStorage) -> None:
    """Gói `VERSION` trong kho, manifest có sha256 từng tệp."""
    for rel, data in PACK_FILES.items():
        await _put(storage, model_export_pack_object(VERSION, rel), data)
    files = {rel: hashlib.sha256(data).hexdigest() for rel, data in PACK_FILES.items()}
    manifest = json.dumps({"version": VERSION, "files": files}).encode()
    await _put(storage, model_export_pack_object(VERSION, MANIFEST), manifest)


async def _snapshot(storage: LocalDiskStorage, job: QueuedExport, body: object) -> None:
    """Ghi đè `snapshot.json` của lượt bằng `body` (dict → JSON, bytes giữ nguyên)."""
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    await _put(storage, model_export_object(job.project_id, job.export_id, MODEL_EXPORT_SNAPSHOT), data)


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Cache gói của worker dưới `tmp_path`."""
    monkeypatch.setenv("MODEL_EXPORT_PACK_CACHE_DIR", str(tmp_path / "packs"))
    return tmp_path / "packs"


@pytest.fixture
def queue(queue_model_export: QueueExport, local_storage: LocalDiskStorage, cache_dir: Path) -> QueueExport:
    """`queue_model_export` + ảnh chụp trỏ tới gói `VERSION` + gói trong kho."""

    async def factory(**kwargs: Any) -> QueuedExport:
        """Một lượt sẵn sàng chạy."""
        job = await queue_model_export(**kwargs)
        await _snapshot(local_storage, job, {"schemaVersion": 1, "floors": [], "versions": {"pack": VERSION}})
        await _seed_pack(local_storage)
        return job

    return factory


_REAL: Final[dict[str, Any]] = {}
"""Dấu cho `_run(plan=_REAL)`: dùng `build_plan` thật."""


async def _run(
    maker: Maker,
    storage: LocalDiskStorage,
    clock: FakeClock,
    job: QueuedExport,
    *,
    mode: str = "ok",
    plan: dict[str, Any] | None = None,
    timeout_s: float | None = None,
) -> None:
    """`compile_model_export` với Blender giả chế độ `mode` và plan cố định (`None` → `_plan()`, `_REAL` → thật)."""
    build = build_plan if plan is _REAL else _stub(plan or _plan())
    await compile_model_export(
        maker, storage, clock, export_id=job.export_id, argv_for=argv_for(mode), timeout_s=timeout_s, build=build
    )


async def _keys(storage: LocalDiskStorage, job: QueuedExport) -> list[str]:
    """Tên object dưới tiền tố của một lượt, sắp tăng."""
    prefix = model_export_prefix(job.project_id, job.export_id)
    return sorted([i.key.rsplit("/", 1)[-1] async for i in storage.list_prefix(prefix)])


async def _row(maker: Maker, export_id: str) -> dict[str, Any]:
    """Dòng `model_exports` đọc lại."""
    sql = text("SELECT status, quality, failure_code, glb_bytes, report_summary FROM model_exports WHERE id = :id")
    async with maker() as db:
        return dict((await db.execute(sql, {"id": export_id})).mappings().one())


async def _status_of(maker: Maker, export_id: str) -> str | None:
    """`status` của lượt, `None` khi dòng đã mất."""
    async with maker() as db:
        found = await db.execute(text("SELECT status FROM model_exports WHERE id = :id"), {"id": export_id})
        return found.scalar_one_or_none()


async def _read(storage: LocalDiskStorage, job: QueuedExport, name: str) -> bytes:
    """Object `name` của lượt."""
    return b"".join([c async for c in storage.open_read(model_export_object(job.project_id, job.export_id, name))])


async def test_run_model_export__J01(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, cache_dir: Path, queue: QueueExport
) -> None:
    """Lượt hợp lệ → `done/ready`, ba tệp + snapshot, report đủ trường, CREDITS gộp mẫu dùng chung, cache đúng gói."""
    job = await queue()

    await _run(db_sessionmaker, local_storage, fake_clock, job)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["quality"], row["glb_bytes"]) == ("done", "ready", len(glb()))
    assert await _keys(local_storage, job) == ["CREDITS.txt", "model.glb", "report.json", "snapshot.json"]
    report = json.loads(await _read(local_storage, job, "report.json"))
    assert (report["quality"], report["pack"], report["stats"]["glbBytes"]) == ("ready", VERSION, len(glb()))
    assert (await _read(local_storage, job, "CREDITS.txt")).decode().splitlines() == [
        "Nguồn mẫu và vật liệu trong tệp:",
        "- library:oak: Tác giả · CC0 · nguồn",
        "- models/chair.glb: Tác giả · CC0 · nguồn",
    ]
    assert (cache_dir / VERSION / "textures" / "oak.jpg").read_bytes() == PACK_FILES["textures/oak.jpg"]


async def test_run_model_export__J01_real_build(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """`build_plan` thật trên ảnh chụp không tầng → kế hoạch rỗng qua `validate_plan`, lượt `done/ready`."""
    job = await queue()

    await _run(db_sessionmaker, local_storage, fake_clock, job, plan=_REAL)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["quality"]) == ("done", "ready")
    assert row["report_summary"]["counts"] == {}


async def test_run_model_export__J01_degraded(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Bản ghi `major` từ Blender + hộp cửa suy biến → `degraded`; đồ bị Blender bỏ không vào CREDITS."""
    job = await queue()
    plan = _plan([_rec("wall", "W-1", "built", "info")], [_rec("furniture", "Furniture_F-2", "skipped", "major")])
    plan["instances"][1]["model"] = "models/khac.glb"

    await _run(db_sessionmaker, local_storage, fake_clock, job, mode="degenerate", plan=plan)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["quality"]) == ("done", "degraded")
    assert row["report_summary"]["counts"] == {"furniture:skipped": 1, "geometry:degraded": 1, "wall:built": 1}
    assert [r["severity"] for r in row["report_summary"]["records"]] == ["major", "major", "info"]
    assert "khac" not in (await _read(local_storage, job, "CREDITS.txt")).decode()


async def test_run_model_export__J01_blocked_mit(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Tường hở → `critical` → `blocked`: không lưu `model.glb`, `glb_bytes` rỗng; mẫu MIT → CREDITS kèm giấy phép."""
    job = await queue()
    plan = _plan()
    plan["instances"][0]["props"]["license"] = "MIT"

    await _run(db_sessionmaker, local_storage, fake_clock, job, mode="open", plan=plan)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["quality"], row["glb_bytes"]) == ("done", "blocked", None)
    assert await _keys(local_storage, job) == ["CREDITS.txt", "report.json", "snapshot.json"]
    report = json.loads(await _read(local_storage, job, "report.json"))
    assert report["geometry"]["open"] == ["Wall_W-1"]
    assert (report["records"][0]["severity"], report["records"][0]["level"]) == ("critical", "L-1")
    assert (await _read(local_storage, job, "CREDITS.txt")).decode().rstrip().endswith(MIT.splitlines()[-1])


async def test_run_model_export__J02(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Blender bị `SIGKILL` không do cha (OOM) → `DEPENDENCY_UNAVAILABLE` (thử lại), dòng vẫn `running`."""
    job = await queue()

    with pytest.raises(AppError) as caught:
        await _run(db_sessionmaker, local_storage, fake_clock, job, mode="killed")

    assert caught.value.code is DEPENDENCY_UNAVAILABLE
    assert (await _row(db_sessionmaker, job.export_id))["status"] == "running"


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("fail", state.MODEL_EXPORT_FAILED),
        ("badglb", state.MODEL_EXPORT_OUTPUT_INVALID),
        ("nogeom", state.MODEL_EXPORT_OUTPUT_INVALID),
    ],
)
async def test_run_model_export__J03(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    mode: str,
    code: str,
) -> None:
    """Blender thoát 1 / GLB sai / thiếu `geometry.json` → lỗi vĩnh viễn; `on_failed` → `failed` + tiền tố rỗng."""
    job = await queue()
    with pytest.raises(PermanentError, match=code):
        await _run(db_sessionmaker, local_storage, fake_clock, job, mode=mode)

    await fail_model_export(db_sessionmaker, local_storage, fake_clock, export_id=job.export_id, code=code)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["failure_code"]) == ("failed", code)
    assert await _keys(local_storage, job) == []


@pytest.mark.parametrize(
    "snapshot",
    [b"{", b"[]", {"schemaVersion": 1, "versions": {"pack": VERSION}}],
    ids=["not-json", "not-object", "no-floors"],
)
async def test_run_model_export__J03_bad_snapshot(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport, snapshot: object
) -> None:
    """Ảnh chụp hỏng hay thiếu `floors` (`build_plan` thật ném) → `MODEL_EXPORT_FAILED`, không gọi Blender."""
    job = await queue()
    await _snapshot(local_storage, job, snapshot)

    with pytest.raises(PermanentError, match=state.MODEL_EXPORT_FAILED):
        await _run(db_sessionmaker, local_storage, fake_clock, job, mode="fail", plan=_REAL)


async def test_run_model_export__J03_invalid_plan(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Kế hoạch phá bất biến (`validate_plan`) → `MODEL_EXPORT_FAILED` trước khi giao Blender."""
    job = await queue()
    plan = _plan()
    plan["prisms"][0]["z1"] = 0

    with pytest.raises(PermanentError, match=state.MODEL_EXPORT_FAILED):
        await _run(db_sessionmaker, local_storage, fake_clock, job, plan=plan)


async def test_run_model_export__J04(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Quá `timeout_s` → `MODEL_EXPORT_TIMEOUT`; `TASK_TIMEOUT` của Celery cũng chốt thành mã đó."""
    job = await queue()
    with pytest.raises(PermanentError, match=state.MODEL_EXPORT_TIMEOUT):
        await _run(db_sessionmaker, local_storage, fake_clock, job, mode="sleep", timeout_s=0.5)

    await fail_model_export(db_sessionmaker, local_storage, fake_clock, export_id=job.export_id, code="TASK_TIMEOUT")

    assert (await _row(db_sessionmaker, job.export_id))["failure_code"] == state.MODEL_EXPORT_TIMEOUT


async def test_run_model_export__J04_cancelled(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Huỷ giữa lượt Blender (giờ mềm) → giết nhóm tiến trình, lỗi đi tiếp; mã lạ chốt `MODEL_EXPORT_FAILED`."""
    job = await queue()
    run = asyncio.create_task(_run(db_sessionmaker, local_storage, fake_clock, job, mode="sleep"))
    await asyncio.sleep(1)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run

    await fail_model_export(db_sessionmaker, local_storage, fake_clock, export_id=job.export_id, code="INTERNAL")

    assert (await _row(db_sessionmaker, job.export_id))["failure_code"] == state.MODEL_EXPORT_FAILED


def _during_build(monkeypatch: pytest.MonkeyPatch, change: Callable[[], Any]) -> None:
    """Chạy `change()` (đổi trạng thái lượt) ngay sau khi worker nạp gói — tức trong lúc lượt đang dựng."""
    real_load = pack_module.load_pack

    async def load_then_change(*args: Any) -> Pack:
        """Đổi trạng thái rồi nạp gói như thật."""
        await change()
        return await real_load(*args)

    monkeypatch.setattr(tasks, "load_pack", load_then_change)


def _changes(maker: Maker, clock: FakeClock, job: QueuedExport) -> dict[str, Callable[[], Any]]:
    """Các cách lượt rời `running` khi worker còn dựng: bị thay (N62 mới), bị lịch quét chốt kẹt, dự án bị xoá."""

    async def superseded() -> None:
        """N62 mới thay lượt này."""
        async with session_scope(maker) as db:
            await state.supersede(db, job.project_id, clock)

    async def failed() -> None:
        """Lịch quét chốt `MODEL_EXPORT_STALLED`."""
        async with session_scope(maker) as db:
            await state.fail(db, job.export_id, state.MODEL_EXPORT_STALLED, clock)

    async def deleted() -> None:
        """Dự án bị xoá, dòng đi theo CASCADE."""
        async with session_scope(maker) as db:
            await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": job.project_id})

    return {"superseded": superseded, "failed": failed, "deleted": deleted}


@pytest.mark.parametrize("change", ["superseded", "failed", "deleted"])
async def test_run_model_export__J05(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """Lượt rời `running` giữa lúc dựng → không ghi kho, không `finish`, xoá object của lượt (cả `snapshot.json`)."""
    job = await queue()
    _during_build(monkeypatch, _changes(db_sessionmaker, fake_clock, job)[change])

    await _run(db_sessionmaker, local_storage, fake_clock, job)

    status = {"superseded": "superseded", "failed": "failed", "deleted": None}[change]
    assert await _status_of(db_sessionmaker, job.export_id) == status
    assert await _keys(local_storage, job) == []


async def test_run_model_export__J05_during_upload(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lượt bị thay **trong lúc** ghi kho → `finish` False: không ghi đè dòng, object vừa ghi bị xoá."""
    job = await queue()
    real_upload = tasks._upload

    async def upload_then_supersede(*args: Any) -> None:
        """Ghi kho như thật rồi N62 mới thay lượt."""
        await real_upload(*args)
        await _changes(db_sessionmaker, fake_clock, job)["superseded"]()

    monkeypatch.setattr(tasks, "_upload", upload_then_supersede)
    await _run(db_sessionmaker, local_storage, fake_clock, job)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["quality"]) == ("superseded", None)
    assert await _keys(local_storage, job) == []


async def test_run_model_export__J05_done_elsewhere(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Worker khác nhận lại cùng id và `done` trước → lượt muộn không ghi đè object của tiền tố dùng chung, không xoá
    gì (NO-903)."""
    job = await queue()

    async def finish_elsewhere() -> None:
        """Worker kia chốt `done` trước."""
        async with session_scope(db_sessionmaker) as db:
            await state.finish(db, job.export_id, fake_clock, quality="ready", report_summary={}, glb_bytes=1)

    _during_build(monkeypatch, finish_elsewhere)
    await _run(db_sessionmaker, local_storage, fake_clock, job)

    row = await _row(db_sessionmaker, job.export_id)
    assert (row["status"], row["glb_bytes"]) == ("done", 1)
    assert await _keys(local_storage, job) == ["snapshot.json"]


async def test_run_model_export__J01_prune_fails(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dọn cache hỏng (worker khác dọn cùng lúc) sau khi lượt đã chốt → lượt vẫn `done`, object còn nguyên."""
    job = await queue()

    def broken_prune(*_: object) -> None:
        """Như `rmtree` của worker khác xoá mất thư mục giữa lúc duyệt."""
        raise FileNotFoundError

    monkeypatch.setattr(tasks, "prune_cache", broken_prune)
    await _run(db_sessionmaker, local_storage, fake_clock, job)

    assert (await _row(db_sessionmaker, job.export_id))["status"] == "done"
    assert await _keys(local_storage, job) == ["CREDITS.txt", "model.glb", "report.json", "snapshot.json"]


async def test_run_model_export__J06(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, queue: QueueExport
) -> None:
    """Lượt đã `done` → `claim` None, no-op; `fail` muộn trên lượt đã xong không xoá gì."""
    job = await queue(status="done")

    await _run(db_sessionmaker, local_storage, fake_clock, job, mode="fail")
    await fail_model_export(
        db_sessionmaker, local_storage, fake_clock, export_id=job.export_id, code=state.MODEL_EXPORT_FAILED
    )

    assert (await _row(db_sessionmaker, job.export_id))["status"] == "done"
    assert await _keys(local_storage, job) == ["snapshot.json"]


@pytest.mark.parametrize("versions", [{"pack": "pack-none"}, {"pack": 3}, None], ids=["no-manifest", "bad", "none"])
async def test_run_model_export__J07(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    queue: QueueExport,
    versions: object,
) -> None:
    """Gói không có manifest, hay ảnh chụp không ghi (đúng kiểu) phiên bản gói → `MODEL_EXPORT_PACK_MISSING`."""
    job = await queue()
    await _snapshot(local_storage, job, {"schemaVersion": 1, "floors": [], "versions": versions})

    with pytest.raises(PermanentError, match=state.MODEL_EXPORT_PACK_MISSING):
        await _run(db_sessionmaker, local_storage, fake_clock, job)
