"""Task xuất GLB phía máy chủ: snapshot → plan.json → Blender → `model.glb` + `report.json` + `CREDITS.txt` (M1-01).

Luồng: `claim` (`None` = lượt đã xong/bị thay, no-op) → đọc `snapshot.json` → nạp gói theo `versions.pack` →
`build_plan` + `validate_plan` → tải tệp gói plan dùng → Blender CPU trong tiến trình con có session riêng (không giữ
`gpu:0`) → kiểm `model.glb` + `geometry.json` → `report.json`/`CREDITS.txt` → đọc lại trạng thái → ghi kho →
`finish` → dọn cache gói. Lượt đã rời `running` (trước khi ghi kho, hay `finish` trả `False`): chỉ xoá tiền tố khi
`superseded|failed`/dòng mất; lượt `done` của worker khác nhận lại cùng id dùng chung tiền tố → không ghi đè, không
xoá (NO-903). Hỏng → `on_failed` ghi `fail` rồi xoá tiền tố.
Session ngắn, không giữ khi chạm kho hay chờ Blender.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import os
import signal
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.model_export.state import (
    FAILURE_CODES,
    MODEL_EXPORT_FAILED,
    MODEL_EXPORT_TIMEOUT,
    claim,
    fail,
    finish,
)
from apps.worker.lighting_bake.tasks import file_chunks
from apps.worker.model_export.blender import blender_argv
from apps.worker.model_export.pack import Pack, fetch_files, load_pack, prune_cache
from apps.worker.model_export.report import (
    PASCAL_LICENSE,
    all_records,
    build_report,
    check_glb,
    credits_text,
    read_geometry,
)
from apps.worker.model_export.settings import ModelExportWorkerSettings, get_worker_settings
from packages.core.clock import Clock, SystemClock
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.db.engine import session_scope, worker_sessionmaker
from packages.domain.model_export.build import build_plan
from packages.domain.model_export.plan.schema import plan_files, validate_plan
from packages.messaging import PermanentError, define_task, runner
from packages.messaging.payloads.model_export import MODEL_EXPORT_SNAPSHOT, MODEL_EXPORT_TASK, ModelExportPayload
from packages.messaging.tasks import TASK_TIMEOUT
from packages.storage.keys import model_export_object, model_export_prefix
from packages.storage.port import ObjectStorage, read_all_capped
from packages.storage.settings import open_worker_storage

__all__ = ["ArgvFor", "compile_model_export", "fail_model_export", "run_model_export"]

_log: Final = logging.getLogger(__name__)

ArgvFor = Callable[[Path, Path, Path], list[str]]
"""`(plan.json, thư mục gói, thư mục ra) -> argv`; test thay Blender bằng `tests/fake_blender.py`."""
BuildPlan = Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]

SUMMARY_RECORDS: Final = 50
LOG_TAIL_BYTES: Final = 2048
_ENV_KEEP: Final = ("PATH", "LANG", "LC_ALL", "PYTHONPATH")
"""Không DSN, không khoá S3: Blender chỉ thấy thư mục tạm (như LB-01)."""
_CONTENT_TYPES: Final = {
    "report.json": "application/json",
    "CREDITS.txt": "text/plain; charset=utf-8",
    "model.glb": "model/gltf-binary",
}
_SELECT_ROW: Final = text("SELECT project_id, status FROM model_exports WHERE id = :id")


@dataclass(frozen=True)
class _Job:
    """Lượt đã nhận: dự án và id, kèm khoá object của nó."""

    project_id: str
    export_id: str

    def key(self, name: str) -> str:
        """Khoá kho của tệp `name` dưới tiền tố lượt."""
        return model_export_object(self.project_id, self.export_id, name)


def _child_env(tmp: Path) -> dict[str, str]:
    """Môi trường tối thiểu, `HOME=TMPDIR=tmp`, ẩn GPU (dựng hình học chỉ cần CPU)."""
    env = {name: os.environ[name] for name in _ENV_KEEP if name in os.environ}
    env["HOME"] = env["TMPDIR"] = str(tmp)
    env["CUDA_VISIBLE_DEVICES"] = ""
    return env


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """Giết cả nhóm tiến trình của Blender để không bỏ lại con mồ côi."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


def _log_tail(log_path: Path, export_id: str, returncode: int | None) -> None:
    """Ghi `LOG_TAIL_BYTES` byte cuối của log Blender khi lượt hỏng."""
    tail = log_path.read_bytes()[-LOG_TAIL_BYTES:].decode("utf-8", "replace")
    _log.warning("model_export_blender_failed", extra={"export_id": export_id, "returncode": returncode, "tail": tail})


async def _spawn(argv: list[str], tmp: Path, *, timeout_s: float, export_id: str) -> None:
    """Chạy Blender; quá hạn → `MODEL_EXPORT_TIMEOUT`, thoát ≠ 0 → `MODEL_EXPORT_FAILED`. Mọi lối ra đều gặt con.

    `-SIGKILL` mà cha không giết là OOM của cgroup: lỗi tạm `DEPENDENCY_UNAVAILABLE` (như LB-01).
    """
    log_path = tmp / "blender.log"
    with log_path.open("wb") as log:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=log,
            stderr=asyncio.subprocess.STDOUT,
            env=_child_env(tmp),
            start_new_session=True,
        )
        try:
            returncode = await asyncio.wait_for(proc.wait(), timeout=timeout_s)
        except TimeoutError:
            _kill_group(proc)
            await proc.wait()
            _log_tail(log_path, export_id, None)
            raise PermanentError(MODEL_EXPORT_TIMEOUT) from None
        except BaseException:
            _kill_group(proc)
            await asyncio.shield(proc.wait())
            raise
    if returncode == 0:
        return
    _log_tail(log_path, export_id, returncode)
    if returncode == -signal.SIGKILL:
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
    raise PermanentError(MODEL_EXPORT_FAILED)


async def _read_snapshot(storage: ObjectStorage, job: _Job, max_bytes: int) -> dict[str, Any]:
    """`snapshot.json` của lượt; không có, quá trần hay không phải object JSON → `MODEL_EXPORT_FAILED`."""
    failed = PermanentError(MODEL_EXPORT_FAILED)
    key = job.key(MODEL_EXPORT_SNAPSHOT)
    data = await read_all_capped(storage, key, max_bytes=max_bytes, too_large=lambda: failed, on_missing=lambda: failed)
    try:
        snapshot = json.loads(data)
    except ValueError:
        raise failed from None
    if not isinstance(snapshot, dict):
        raise failed
    return snapshot


def _pack_version(snapshot: Mapping[str, Any]) -> str:
    """`versions.pack` của ảnh chụp; thiếu hay sai kiểu → `""` (`load_pack` báo `MODEL_EXPORT_PACK_MISSING`)."""
    versions = snapshot.get("versions")
    version = versions.get("pack") if isinstance(versions, dict) else None
    return version if isinstance(version, str) else ""


def _checked_plan(build: BuildPlan, snapshot: Mapping[str, Any], pack: Pack, export_id: str) -> dict[str, Any]:
    """Kế hoạch đã qua `validate_plan`; ảnh chụp sai dạng hay kế hoạch phá bất biến → `MODEL_EXPORT_FAILED` (thử lại
    không đổi được kết quả)."""
    try:
        plan = build(snapshot, pack.tables)
        validate_plan(plan)
    except (KeyError, TypeError, ValueError) as exc:
        _log.error("model_export_plan_invalid", extra={"export_id": export_id, "error": repr(exc)})
        raise PermanentError(MODEL_EXPORT_FAILED) from exc
    return plan


async def _prepare(
    storage: ObjectStorage, job: _Job, settings: ModelExportWorkerSettings, build: BuildPlan
) -> tuple[Pack, dict[str, Any], str | None]:
    """Ảnh chụp → gói → kế hoạch → tệp gói plan dùng vào cache; trả cả văn bản giấy phép MIT nếu gói có."""
    snapshot = await _read_snapshot(storage, job, settings.model_export_snapshot_max_bytes)
    pack = await load_pack(storage, _pack_version(snapshot), settings.model_export_pack_cache_dir)
    plan = _checked_plan(build, snapshot, pack, job.export_id)
    missing = await fetch_files(storage, pack, plan_files(plan))
    if missing:
        _log.warning("model_export_pack_files_missing", extra={"export_id": job.export_id, "files": missing[:20]})
    has_mit = not await fetch_files(storage, pack, [PASCAL_LICENSE])
    return pack, plan, (pack.root / PASCAL_LICENSE).read_text(encoding="utf-8") if has_mit else None


def _outputs(
    plan: Mapping[str, Any], pack: Pack, out: Path, mit_text: str | None, max_bytes: int, started: float
) -> tuple[dict[str, Any], int]:
    """Kiểm đầu ra của Blender rồi ghi `report.json` + `CREDITS.txt` vào `out`; trả `(report, cỡ glb)`."""
    glb_bytes = check_glb(out / "model.glb", max_bytes)
    geometry = read_geometry(out / "geometry.json")
    stats = {"glbBytes": glb_bytes, "seconds": round(time.monotonic() - started, 2)}
    report = build_report(plan, all_records(plan, pack.records, geometry), geometry, stats)
    skipped = {r["id"] for r in geometry.get("records", []) if r.get("status") == "skipped"}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    (out / "CREDITS.txt").write_text(credits_text(plan, skipped, mit_text), encoding="utf-8")
    return report, glb_bytes


async def _upload(storage: ObjectStorage, job: _Job, out: Path, blocked: bool, max_bytes: int) -> None:
    """Ghi `report.json`, `CREDITS.txt` và — trừ lượt `blocked` (N64 không phục vụ) — `model.glb` theo luồng."""
    for name, content_type in _CONTENT_TYPES.items():
        if name != "model.glb" or not blocked:
            await storage.put(job.key(name), file_chunks(out / name), content_type=content_type, max_bytes=max_bytes)


async def _row_of(sessionmaker: async_sessionmaker[AsyncSession], export_id: str) -> tuple[str, str] | None:
    """`(project_id, status)` của lượt, `None` khi dòng không còn (dự án đã xoá, CASCADE)."""
    async with sessionmaker() as db:
        found = (await db.execute(_SELECT_ROW, {"id": export_id})).one_or_none()
    return None if found is None else (found.project_id, found.status)


async def _still_mine(sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, job: _Job) -> bool:
    """Lượt còn `running` → `True`. Khác → `False`: đã `superseded|failed` hay dòng đã mất → xoá tiền tố (không dòng nào
    dùng); đã `done` (worker khác nhận lại cùng id và xong trước, cùng tiền tố) → giữ nguyên (NO-903)."""
    row = await _row_of(sessionmaker, job.export_id)
    status = None if row is None else row[1]
    if status == "running":
        return True
    _log.warning("model_export_finish_skipped", extra={"export_id": job.export_id, "status": status})
    if status in (None, "superseded", "failed"):
        await storage.delete_prefix(model_export_prefix(job.project_id, job.export_id))
    return False


async def _settle(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    clock: Clock,
    job: _Job,
    report: Mapping[str, Any],
    glb: int,
) -> None:
    """`finish` lượt; `False` (trạng thái đổi giữa lúc ghi kho) → dọn như `_still_mine`."""
    blocked = report["quality"] == "blocked"
    summary = {"counts": report["counts"], "records": report["records"][:SUMMARY_RECORDS]}
    glb_bytes = None if blocked else glb
    async with session_scope(sessionmaker) as db:
        done = await finish(
            db, job.export_id, clock, quality=report["quality"], report_summary=summary, glb_bytes=glb_bytes
        )
    if not done:
        await _still_mine(sessionmaker, storage, job)


def _prune(settings: ModelExportWorkerSettings, keep: str) -> None:
    """Dọn cache gói sau khi lượt đã chốt; hỏng (worker khác dọn cùng lúc) chỉ ghi log — không làm hỏng lượt đã xong."""
    try:
        prune_cache(settings.model_export_pack_cache_dir, keep, settings.model_export_pack_cache_max_bytes)
    except OSError as exc:
        _log.warning("model_export_prune_failed", extra={"error": type(exc).__name__})


async def compile_model_export(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    clock: Clock,
    *,
    export_id: str,
    argv_for: ArgvFor | None = None,
    timeout_s: float | None = None,
    build: BuildPlan = build_plan,
) -> None:
    """Một lượt xuất đầy đủ (lõi của task); `argv_for`/`timeout_s`/`build` chỉ để test thay ranh giới."""
    async with session_scope(sessionmaker) as db:
        project_id = await claim(db, export_id, clock)
    if project_id is None:
        _log.info("model_export_not_claimable", extra={"export_id": export_id})
        return
    job, settings, started = _Job(project_id, export_id), get_worker_settings(), time.monotonic()
    pack, plan, mit_text = await _prepare(storage, job, settings, build)
    argv = argv_for or functools.partial(blender_argv, settings.blender_bin)
    max_bytes = settings.model_export_max_output_bytes
    with tempfile.TemporaryDirectory(prefix="model-export-") as tmp_name:
        tmp = Path(tmp_name)
        plan_path, out = tmp / "plan.json", tmp / "out"
        out.mkdir()
        plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        timeout = timeout_s or settings.model_export_timeout_s
        await _spawn(argv(plan_path, pack.root, out), tmp, timeout_s=timeout, export_id=export_id)
        report, glb_bytes = _outputs(plan, pack, out, mit_text, max_bytes, started)
        if not await _still_mine(sessionmaker, storage, job):
            return
        await _upload(storage, job, out, report["quality"] == "blocked", max_bytes)
    await _settle(sessionmaker, storage, clock, job, report, glb_bytes)
    _prune(settings, pack.manifest.version)


async def fail_model_export(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, clock: Clock, *, export_id: str, code: str
) -> None:
    """Chốt `failed` rồi xoá cả tiền tố của lượt — xoá **sau** commit; `fail` trả `False` → không xoá gì.

    Mã chung của `define_task` không thuộc `FAILURE_CODES` của bảng: `TASK_TIMEOUT` → `MODEL_EXPORT_TIMEOUT`, còn lại
    → `MODEL_EXPORT_FAILED`.
    """
    if code not in FAILURE_CODES:
        code = MODEL_EXPORT_TIMEOUT if code == TASK_TIMEOUT else MODEL_EXPORT_FAILED
    row = await _row_of(sessionmaker, export_id)
    async with session_scope(sessionmaker) as db:
        failed = await fail(db, export_id, code, clock)
    if failed and row is not None:
        await storage.delete_prefix(model_export_prefix(row[0], export_id))


async def _fail_with_process_resources(export_id: str, code: str) -> None:
    """Chốt `failed` bằng tài nguyên thật, dựng **trong** vòng sự kiện của `runner()`."""
    clock = SystemClock()
    await fail_model_export(worker_sessionmaker(), open_worker_storage(clock), clock, export_id=export_id, code=code)


def _on_failed(payload: ModelExportPayload, code: str) -> None:
    """`on_failed` của `define_task`: đánh `failed` và dọn tiền tố trên vòng sự kiện dùng chung."""
    _log.error("model_export_failed", extra={"export_id": payload.export_id, "code": code})
    runner().run(_fail_with_process_resources(payload.export_id, code))


@define_task(name=MODEL_EXPORT_TASK, payload=ModelExportPayload, on_failed=_on_failed)
async def run_model_export(payload: ModelExportPayload) -> None:
    """Hàm task mỏng: dựng tài nguyên thật rồi gọi lõi `compile_model_export`."""
    clock = SystemClock()
    await compile_model_export(worker_sessionmaker(), open_worker_storage(clock), clock, export_id=payload.export_id)
