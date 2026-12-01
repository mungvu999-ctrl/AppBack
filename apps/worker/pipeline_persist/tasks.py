"""Khai task `pipeline.persist.run` (B5-06b [2]); toàn bộ nghiệp vụ ở `service.py`.

Hàm task mỏng theo BE-00 §7 "Khuôn task": dựng tài nguyên tiến trình (sessionmaker, kho,
đồng hồ) rồi gọi lõi. Lỗi tạm, hết hạn thử lại và thông điệp độc do `define_task` lo, nên ở
đây không có `try`; `on_failed` chạy `fail_step` trên vòng sự kiện dùng chung của tiến trình
worker (`runner()`), không `asyncio.run` riêng mỗi lượt.
"""

import logging
import time
from typing import Final

from apps.worker.pipeline_persist.service import fail_step, run_persist
from packages.core.clock import SystemClock
from packages.db.engine import worker_sessionmaker
from packages.messaging.payloads.pipeline import RunStepPayload
from packages.messaging.redis import ProcessLocal
from packages.messaging.tasks import define_task, runner
from packages.storage.port import ObjectStorage
from packages.storage.settings import open_worker_storage

PERSIST_TASK: Final = "pipeline.persist.run"
"""Tên task; B5-06c gửi nó khi `persisted_revision` của lượt còn NULL (B5-06b [2])."""
_log: Final = logging.getLogger(__name__)


_STORAGE: Final = ProcessLocal[ObjectStorage](open_worker_storage)


def reset_persist_storage() -> None:
    """Chỉ cho test: quên kho đã nhớ giữa các lượt (URL kho đổi giữa các lượt test)."""
    _STORAGE.reset()


async def _fail_on_loop(payload: RunStepPayload, code: str) -> None:
    """Thân của `on_failed`; `worker_sessionmaker()` đòi vòng sự kiện nên phải gọi trong đây."""
    await fail_step(payload, code, sessionmaker=worker_sessionmaker(), clock=SystemClock())


def fail_persist_step(payload: RunStepPayload, code: str) -> None:
    """`on_failed` đồng bộ mà `define_task` gọi; chạy lõi async trên vòng sự kiện của tiến trình."""
    runner().run(_fail_on_loop(payload, code))


@define_task(name=PERSIST_TASK, payload=RunStepPayload, on_failed=fail_persist_step)
async def persist_pipeline_result(payload: RunStepPayload) -> None:
    """Ghi lớp AI đã dựng vào tài liệu tầng, báo `aiCompleted`, xếp bước chất lượng ([6])."""
    started = time.monotonic()
    status = "failed"
    try:
        await run_persist(
            payload,
            sessionmaker=worker_sessionmaker(),
            storage=_STORAGE.get(),
            clock=SystemClock(),
        )
        status = "completed"
    finally:
        _log.info(
            "pipeline_step_timing",
            extra={
                "run_id": payload.run_id,
                "step": "persist",
                "status": status,
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )
