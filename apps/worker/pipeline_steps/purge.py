"""Lõi lịch dọn artifact `runs/` của lượt đã kết thúc (B5-06c [6] "run_pipeline_artifact_purge")."""

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from sqlalchemy import ColumnElement, and_, exists, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from apps.worker.pipeline_orchestrate.keys import run_prefix
from apps.worker.pipeline_orchestrate.pins import mark_artifacts_purged
from apps.worker.pipeline_steps.settings import get_steps_settings
from packages.core.clock import Clock
from packages.core.errors import AppError
from packages.db.models.drawings import PipelineRunRow, UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.pipeline_orchestrate import PipelineRunModelsRow
from packages.storage.port import ObjectStorage

_log: Final = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _DueRun:
    """Một dòng đến hạn dọn: đủ ba phần khoá kho (`run_prefix`) cộng `run_id` để đánh dấu."""

    run_id: str
    project_id: str
    level_id: str
    upload_id: str


def _has_newer(*statuses: str) -> ColumnElement[bool]:
    """Tầng của lượt đang xét có lượt mới hơn (theo `created_at, id`), chưa bị thay, trạng thái thuộc `statuses`."""
    newer = aliased(PipelineRunRow)
    return exists().where(
        newer.floor_pk == PipelineRunRow.floor_pk,
        newer.status.in_(statuses),
        newer.superseded_by.is_(None),
        tuple_(newer.created_at, newer.id) > tuple_(PipelineRunRow.created_at, PipelineRunRow.id),
    )


def _still_read() -> ColumnElement[bool]:
    """Lượt mà route còn đọc artifact (NHA-41): lượt `completed` mới nhất chưa bị thay của tầng
    (`spatial_read.detected.latest_run`) và lượt `completed|failed` mới nhất chưa bị thay (`drawing_sets.service`)."""
    return and_(
        PipelineRunRow.superseded_by.is_(None),
        or_(
            and_(PipelineRunRow.status == "completed", ~_has_newer("completed")),
            ~_has_newer("completed", "failed"),
        ),
    )


async def _select_due(sessionmaker: async_sessionmaker[AsyncSession], clock: Clock, *, batch: int) -> list[_DueRun]:
    """Một `SELECT` không khoá: tối đa `batch` lượt `completed|failed` quá hạn giữ, cũ nhất trước, trừ `_still_read`.

    Mở và đóng session ngay trong hàm này — không giữ nó qua lượt xoá kho ở người gọi (K36).
    """
    cutoff = clock.now() - timedelta(seconds=get_steps_settings().PIPELINE_ARTIFACT_RETENTION_S)
    stmt = (
        select(
            PipelineRunModelsRow.run_id,
            UploadRow.project_id,
            FloorRow.level_id,
            PipelineRunRow.upload_id,
        )
        .select_from(PipelineRunModelsRow)
        .join(PipelineRunRow, PipelineRunRow.id == PipelineRunModelsRow.run_id)
        .join(UploadRow, UploadRow.id == PipelineRunRow.upload_id)
        .join(FloorRow, FloorRow.pk == PipelineRunRow.floor_pk)
        .where(
            PipelineRunModelsRow.artifacts_purged_at.is_(None),
            PipelineRunRow.status.in_(("completed", "failed")),
            PipelineRunRow.updated_at < cutoff,
            ~_still_read(),
        )
        .order_by(PipelineRunRow.updated_at, PipelineRunModelsRow.run_id)
        .limit(batch)
    )
    async with sessionmaker() as db:
        rows = (await db.execute(stmt)).all()
    return [_DueRun(run_id=r, project_id=p, level_id=lvl, upload_id=u) for r, p, lvl, u in rows]


async def run_pipeline_artifact_purge(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, clock: Clock, *, batch: int
) -> None:
    """Xoá `run_prefix(…)` của lượt `completed|failed` quá hạn giữ, rồi đánh dấu đã dọn.

    Mỗi dòng: xoá kho trước (ngoài mọi session), rồi một giao dịch ngắn đánh dấu — không gộp
    hai việc vào một giao dịch vì lượt xoá kho không phải SQL (K36). Kho hỏng ở một dòng
    (`AppError` của `delete_prefix`: mất kết nối, hay vài object không xoá được) → log rồi bỏ
    **chỉ** dòng đó, không đánh dấu: lượt lịch sau (24h) chọn lại nó, còn các dòng khác của lô
    vẫn được dọn — một object hỏng mãi không chặn cả hàng dọn. Lỗi khác (bug) vẫn nổi lên.
    """
    for due in await _select_due(sessionmaker, clock, batch=batch):
        prefix = run_prefix(
            project_id=due.project_id, level_id=due.level_id, upload_id=due.upload_id, run_id=due.run_id
        )
        try:
            await storage.delete_prefix(prefix)
        except AppError as exc:
            _log.warning("pipeline_artifact_purge_failed", extra={"run_id": due.run_id, "code": exc.code.code})
            continue
        async with sessionmaker() as db:
            await mark_artifacts_purged(db, run_id=due.run_id, at=clock.now())
            await db.commit()
