"""Lịch nền của xuất GLB (khuôn `apps/api/lighting_bake/jobs.py`): `sweep_model_exports` mỗi 5 phút.

`apps/worker` nhập module này để chạy beat, nên chỉ nhập `packages.*` và `state`/`settings` (không `apps.api.core`,
`fastapi`, `starlette`). Một lượt quét, trong **một** giao dịch:

1. chốt `failed` `MODEL_EXPORT_STALLED` lượt `queued` cũ hơn 2 giờ (`created_at`) và `running` nhận lần cuối cũ hơn
   15 phút — worker chết hay broker mất tin nhắn;
2. gửi lại task của lượt `queued` im quá 10 phút, đẩy `updated_at` lên để lượt sau không gửi lặp (gửi sau commit);
3. dọn: mỗi dự án giữ object của 5 lượt `done` mới nhất (mọi chất lượng, kể cả `blocked`); dòng cũ hơn giữ lại với
   `glb_bytes = NULL` và `report_summary.pruned = true`;
4. dọn `snapshot.json` của lượt `superseded` đã quá trần `running`: lượt bị thay khi còn `queued` không có worker nào
   dọn hộ (lượt bị thay khi đang chạy tự dọn ở `finish → False`). Đánh dấu `pruned` như bước 3 để không dọn lặp.

Object của các lượt bị chốt/dọn xoá **sau** commit: worker còn sống mà bị chốt thì `finish` trả `False`, đọc lại thấy
`failed` và tự xoá lại phần nó vừa ghi.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.model_export.settings import ModelExportSettings, get_model_export_settings
from apps.api.model_export.state import MODEL_EXPORT_STALLED
from packages.core.clock import Clock, SystemClock
from packages.core.errors import AppError
from packages.db.engine import worker_sessionmaker
from packages.db.hooks import after_commit_idle, on_after_commit
from packages.messaging import periodic, send_task
from packages.messaging.payloads.model_export import MODEL_EXPORT_TASK, ModelExportPayload
from packages.storage.keys import model_export_prefix
from packages.storage.port import ObjectStorage

__all__ = ["SWEEP_TASK", "SweepResult", "run_model_export_sweep", "sweep_model_exports"]

_log: Final = logging.getLogger(__name__)

SWEEP_TASK: Final = "default.model_export.sweep"
SWEEP_EVERY: Final = timedelta(minutes=5)
SWEEP_BATCH: Final = 100

_FAIL_STALLED: Final = text(
    "UPDATE model_exports SET status = 'failed', failure_code = :code, ended_at = :now, updated_at = :now "
    "WHERE (status = 'queued' AND created_at < :queued_cutoff) "
    "OR (status = 'running' AND COALESCE(started_at, updated_at) < :running_cutoff) RETURNING id, project_id"
)
_RESEND: Final = text(
    "SELECT id FROM model_exports WHERE status = 'queued' AND updated_at < :cutoff "
    "ORDER BY updated_at, id LIMIT :batch FOR UPDATE SKIP LOCKED"
)
_TOUCH: Final = text("UPDATE model_exports SET updated_at = :now WHERE id = ANY(:ids)")
_PRUNE_DONE: Final = text(
    "UPDATE model_exports SET glb_bytes = NULL, updated_at = :now, "
    "report_summary = COALESCE(report_summary, '{}'::jsonb) || '{\"pruned\": true}'::jsonb WHERE id IN ("
    "SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY project_id ORDER BY created_at DESC, id DESC) AS rn "
    "FROM model_exports WHERE status = 'done' AND NOT COALESCE((report_summary ->> 'pruned')::boolean, false)) t "
    "WHERE t.rn > :keep LIMIT :batch) RETURNING id, project_id"
)
"""Đánh dấu đã dọn bằng `report_summary.pruned` (không bằng `glb_bytes`): bản `blocked` không có GLB nhưng vẫn có
`snapshot.json`/`report.json`/`CREDITS.txt` cần xoá theo cùng luật giữ bản. Xếp hạng chỉ trên bản chưa dọn (bản đã dọn
luôn cũ hơn 5 bản giữ, nên thứ hạng không đổi) để bảng lớn dần mà mỗi lượt quét không đánh số lại mọi dòng `done`."""
_CLEAN_SUPERSEDED: Final = text(
    "UPDATE model_exports SET updated_at = :now, "
    "report_summary = COALESCE(report_summary, '{}'::jsonb) || '{\"pruned\": true}'::jsonb WHERE id IN ("
    "SELECT id FROM model_exports WHERE status = 'superseded' AND updated_at < :cutoff "
    "AND NOT COALESCE((report_summary ->> 'pruned')::boolean, false) LIMIT :batch) RETURNING id, project_id"
)


@dataclass(frozen=True, slots=True)
class SweepResult:
    """Số lượt bị chốt `failed`, được gửi lại và bị dọn object trong một lượt quét."""

    failed: int
    resent: int
    pruned: int


def _send_later(db: AsyncSession, export_id: str) -> None:
    """Đăng ký gửi task xuất cho `export_id` sau khi giao dịch của `db` commit."""
    on_after_commit(db, lambda: send_task(MODEL_EXPORT_TASK, ModelExportPayload(export_id=export_id)))


async def _resend(db: AsyncSession, now: datetime, cutoff: datetime, batch: int) -> int:
    """Lượt `queued` im trước `cutoff` → đẩy `updated_at`, gửi lại task sau commit; trả số lượt. `SKIP LOCKED`: hai
    beat chồng nhau không gửi lặp."""
    ids = list((await db.execute(_RESEND, {"cutoff": cutoff, "batch": batch})).scalars())
    if ids:
        await db.execute(_TOUCH, {"now": now, "ids": ids})
    for export_id in ids:
        _send_later(db, export_id)
    return len(ids)


async def _sweep_rows(
    db: AsyncSession, settings: ModelExportSettings, now: datetime, batch: int
) -> tuple[list[tuple[str, str]], int, list[tuple[str, str]]]:
    """Bốn bước trên DB (chưa commit); trả `(lượt bị chốt, số lượt gửi lại, lượt bị dọn)` dạng `(id, project_id)`.

    Chốt trước gửi lại: lượt vừa quá 2 giờ không bị gửi lại rồi hỏng ngay trong cùng lượt.
    """
    running_cutoff = now - timedelta(seconds=settings.model_export_running_max_age_s)
    stalled = {
        "code": MODEL_EXPORT_STALLED,
        "now": now,
        "queued_cutoff": now - timedelta(seconds=settings.model_export_queued_max_age_s),
        "running_cutoff": running_cutoff,
    }
    failed = list((await db.execute(_FAIL_STALLED, stalled)).tuples())
    resent = await _resend(db, now, now - timedelta(seconds=settings.model_export_resend_after_s), batch)
    prune = {"now": now, "keep": settings.model_export_keep_done, "batch": batch}
    pruned = list((await db.execute(_PRUNE_DONE, prune)).tuples())
    clean = {"now": now, "cutoff": running_cutoff, "batch": batch}
    pruned += list((await db.execute(_CLEAN_SUPERSEDED, clean)).tuples())
    return failed, resent, pruned


async def _delete_objects(storage: ObjectStorage, rows: list[tuple[str, str]]) -> None:
    """Xoá tiền tố của từng lượt `(id, project_id)`; một lần xoá hỏng chỉ ghi log rồi đi tiếp (dòng đã đánh dấu, lượt
    quét sau không chọn lại — NO-914)."""
    for export_id, project_id in rows:
        try:
            await storage.delete_prefix(model_export_prefix(project_id, export_id))
        except (AppError, OSError) as exc:
            _log.warning("model_export_delete_failed", extra={"export_id": export_id, "error": type(exc).__name__})


async def run_model_export_sweep(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    clock: Clock,
    *,
    batch: int = SWEEP_BATCH,
) -> SweepResult:
    """Một lượt quét: chốt lượt kẹt, gửi lại lượt `queued` quá hạn, dọn bản `done` cũ và lượt `superseded` cũ; xoá
    object của các lượt đó sau commit."""
    async with sessionmaker() as db:
        failed, resent, pruned = await _sweep_rows(db, get_model_export_settings(), clock.now(), batch)
        await db.commit()
        # Gửi sau commit chạy trên executor riêng: chờ xong rồi mới trả (như `lighting_bake/jobs.py`).
        await after_commit_idle(db)
    for export_id, _ in failed:
        _log.warning("model_export_stalled", extra={"export_id": export_id})
    await _delete_objects(storage, [*failed, *pruned])
    return SweepResult(failed=len(failed), resent=resent, pruned=len(pruned))


@periodic(SWEEP_TASK, every=SWEEP_EVERY)
async def sweep_model_exports() -> None:
    """Hàm lịch: dựng tài nguyên thật rồi gọi lõi quét. Kho nhập trễ (`minio` kéo `argon2`, phá ranh giới "jobs không
    nhập argon2" nếu nhập ở đầu module — như `lighting_bake/jobs.py`)."""
    from packages.storage.settings import open_worker_storage

    clock = SystemClock()
    result = await run_model_export_sweep(worker_sessionmaker(), open_worker_storage(clock), clock)
    _log.info("model_export_sweep", extra={"failed": result.failed, "resent": result.resent, "pruned": result.pruned})
