"""Lõi lịch quét bù lượt chạy kẹt (B5-06c [6] "run_stuck_pipeline_sweep", BE-00 §7 "Chuỗi nhiều bước").

Một lượt `running` kẹt khi thông điệp bước hiện tại mất (worker chết giữa `acks_late`, rollback
bỏ callback J09): DB vẫn `running`, hàng rỗng, không ai đẩy bước. Lõi gửi **lại** bước đang dở
tối đa `PIPELINE_STEP_REQUEUE_MAX` lần rồi mới đánh `PIPELINE_STEP_TIMEOUT` — gửi lại an toàn vì
mọi bước sau đều bỏ giao lặp (`record_step` trả `None` khi bước lùi, `queue_infer` bỏ họ đã có
trong `used`).

Hai bất biến đắt giá:
- **Redis trước mọi session** (K36): `LLEN` của hai hàng đọc xong mới mở session, nên broker treo
  không giữ một kết nối pool nào; hàng không đọc được coi như **còn việc** (thà chậm một nhịp 5
  phút hơn gửi lại một bước còn đang chạy).
- **Mốc im gồm `last_used_at`**: `pins.record_used` ghi bằng `text()` thuần nên `TimestampMixin.
  onupdate` không chạy — chỉ `last_used_at` đổi khi một bước ML vừa xong. Bỏ cột đó khỏi `greatest`
  là gửi lại chính suy luận đang chạy (lãng phí GPU) và đốt một lượt `step_requeue_count`.
- **Hàng ML còn việc chỉ giữ lượt khi còn worker nghe nó** (NO-1188): không worker nào trả lời suốt `ML_DOWN_S` thì
  lượt ở bước ML im quá ngưỡng đầu hỏng ngay `PIPELINE_STALLED`, không gửi lại (không ai nhận). Trước đây hàng đầy
  giữ lượt tới `PIPELINE_RUN_MAX_S`, người dùng đợi hơn 8 giờ. Hàng CPU còn việc cũng không giữ lượt đó, chỉ bắt im
  lâu hơn (`STALLED_CPU_BUSY_FACTOR`).
- **Mốc im đọc hai lần**: một lần không khoá để chọn lô, một lần dưới `lock_run` + `load_pins(
  for_update=True)` — kết quả thật tới giữa hai lần đọc thì lượt bị bỏ khỏi lượt quét này.

`pending` không thuộc lõi này (B2-04 lo lượt chưa khởi động).
"""

import asyncio
import logging
from typing import Final

from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError
from sqlalchemy import ARRAY, Text, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawings.errors import PIPELINE_STALLED
from apps.api.drawings.runs import RunRow, lock_run, publish_progress_after_commit, record_step, send_start_after_commit
from apps.worker.pipeline_orchestrate.dispatch import INFER_TASKS, is_multistorey, queue_infer
from apps.worker.pipeline_orchestrate.pins import RunPins, load_pins, set_step_requeue
from apps.worker.pipeline_steps.errors import PIPELINE_RESULT_INVALID, PIPELINE_STEP_TIMEOUT
from apps.worker.pipeline_steps.settings import StepsSettings, get_steps_settings
from apps.worker.pipeline_steps.step_done import BUILD_STEP, BUILD_TASK, QUALITY_TASK, load_run_context, queue_build
from packages.core.clock import Clock
from packages.db.engine import session_scope
from packages.db.hooks import after_commit_idle, on_after_commit
from packages.messaging.celery_app import BROKER_CONNECTION_ERRORS, queue_for, queue_has_worker, send_task
from packages.messaging.payloads.pipeline import RunStepPayload
from packages.ml_contracts.families import MODEL_FAMILIES
from packages.ml_contracts.payloads import PAGE_VECTORS_NAME, PAGE_VECTORS_STEP

_log: Final = logging.getLogger(__name__)

LLEN_TIMEOUT_S: Final = 1.0
"""Trần đọc một `LLEN`; quá hạn → hàng coi như còn việc (`broker` treo không được giữ lịch)."""

ML_QUEUE: Final = queue_for(INFER_TASKS["wallSegmentation"])
CPU_QUEUE: Final = queue_for(BUILD_TASK)
"""Khoá danh sách kombu của hai hàng, suy từ chính tên task sẽ gửi (không chép tên hàng, R-07)."""

ML_PING_TIMEOUT_S: Final = 5.0
"""Thời gian đợi worker trả lời một lượt hỏi, như healthcheck của `ml` (compose); chỉ hỏi khi hàng ML còn việc."""
ML_DOWN_S: Final = 14 * 60.0
"""Không worker nào trả lời suốt ngần này mới coi là chết: bốn nhịp quét 5 phút liền (trừ sai số nhịp), đủ dài cho
một lượt deploy hay làm ấm model (≤ 5 phút)."""
ML_MISSING_KEY: Final = "sweep:ml_missing_since"
"""`"<đầu> <cuối>"`: giây epoch lượt vắng đầu và cuối của chuỗi vắng liền (DB broker). Ngoài mẫu ACL của `ml`."""
ML_MISSING_GAP_S: Final = 450
"""Hai lượt vắng cách nhau quá ngần này (hơn một nhịp quét, chưa tới hai) là có lượt ở giữa không thấy vắng (hàng rỗng,
broker lỗi, lịch ngừng): đếm lại từ đầu."""
STALLED_CPU_BUSY_FACTOR: Final = 3
"""Hàng CPU còn việc thì kết quả ML đã xong có thể còn nằm trong đó: ngưỡng im để đánh hỏng nhân ba (30 phút)."""

_ML_STEPS: Final = list(MODEL_FAMILIES)

_CANDIDATES: Final = text(
    "SELECT r.id FROM pipeline_runs r JOIN pipeline_run_models m ON m.run_id = r.id"
    " WHERE r.status = 'running' AND r.superseded_by IS NULL"
    " AND :now - greatest(r.updated_at, m.updated_at, m.last_used_at)"
    " >= make_interval(secs => CASE WHEN :ml_down AND r.current_step = ANY(:ml_steps) THEN :stalled_after"
    " ELSE :after * power(2, m.step_requeue_count) END)"
    " AND ((:ml_down AND r.current_step = ANY(:ml_steps))"
    " OR NOT (:cpu_busy OR (:ml_busy AND r.current_step = ANY(:ml_steps)))"
    " OR (r.started_at IS NOT NULL AND :now - r.started_at > make_interval(secs => :run_max)))"
    " ORDER BY greatest(r.updated_at, m.updated_at, m.last_used_at), r.id LIMIT :batch"
).bindparams(bindparam("ml_steps", type_=ARRAY(Text)))
"""Chọn lô: lượt chờ hàng bị loại **trong** `WHERE` nên không chiếm suất `LIMIT` ([6] bước 2).

`r.id` phá hoà ở `ORDER BY` (khuôn `purge._select_due`): nhiều lượt cùng mốc im là chuyện thường
(ghi trong một giao dịch, hay cùng một nhịp `now()`), mà `LIMIT` không có khoá phụ thì Postgres
được chọn tập con tuỳ ý — một lượt có thể bị bỏ qua nhiều lượt quét liền.
"""

_IDLE_MARK: Final = text(
    "SELECT greatest(r.updated_at, m.updated_at, m.last_used_at) FROM pipeline_runs r"
    " JOIN pipeline_run_models m ON m.run_id = r.id WHERE r.id = :run_id"
)
"""Mốc im đọc lại dưới khoá; cùng công thức `greatest` với `_CANDIDATES` (một định nghĩa, R-02)."""


async def _queue_length(broker: AsyncRedis, key: str) -> int | None:
    """`LLEN key`; quá `LLEN_TIMEOUT_S` hay Redis lỗi → `None` (người gọi coi như còn việc)."""
    try:
        return await asyncio.wait_for(broker.llen(key), LLEN_TIMEOUT_S)
    except (TimeoutError, RedisError) as exc:
        _log.warning("sweep_queue_unreadable", extra={"queue": key, "reason": type(exc).__name__})
        return None


def _stalled_after(settings: StepsSettings, *, cpu_busy: bool) -> float:
    """Số giây im để lượt ở bước ML bị đánh hỏng khi worker ML đã chết."""
    return float(settings.PIPELINE_STEP_REQUEUE_AFTER_S * (STALLED_CPU_BUSY_FACTOR if cpu_busy else 1))


async def _ml_down(broker: AsyncRedis, clock: Clock) -> bool:
    """Mọi lượt hỏi liền nhau suốt `ML_DOWN_S` đều không worker nào nghe hàng ML trả lời.

    Không hỏi được (Redis lỗi) → `False`, coi như còn sống.

    Hỏi qua điều khiển từ xa của Celery chứ không đọc khoá nhịp tim do `ml` ghi: worker `ml` bản cũ cũng trả lời, nên
    deploy từng phần không bị nhầm là chết, và `ml` không cần thêm quyền Redis nào.
    """
    try:
        if await asyncio.to_thread(queue_has_worker, ML_QUEUE, timeout_s=ML_PING_TIMEOUT_S):
            await broker.delete(ML_MISSING_KEY)
            return False
        now = clock.now().timestamp()
        first, last = map(float, (await broker.get(ML_MISSING_KEY) or f"{now} {now}").split())
        if now - last > ML_MISSING_GAP_S:
            first = now
        await broker.set(ML_MISSING_KEY, f"{first} {now}", ex=ML_MISSING_GAP_S)
    except (OSError, RedisError, *BROKER_CONNECTION_ERRORS) as exc:
        _log.warning("sweep_ml_worker_unknown", extra={"reason": type(exc).__name__})
        return False
    missing_s = now - first
    _log.warning("sweep_ml_worker_missing", extra={"missing_s": missing_s})
    return missing_s >= ML_DOWN_S


async def _candidates(
    db: AsyncSession, clock: Clock, settings: StepsSettings, *, batch: int, cpu_busy: bool, ml_busy: bool, ml_down: bool
) -> list[str]:
    """Id các lượt im quá ngưỡng lùi, cũ trước; không khoá dòng nào."""
    params = {
        "now": clock.now(),
        "after": float(settings.PIPELINE_STEP_REQUEUE_AFTER_S),
        "run_max": float(settings.PIPELINE_RUN_MAX_S),
        "cpu_busy": cpu_busy,
        "ml_busy": ml_busy,
        "ml_down": ml_down,
        "stalled_after": _stalled_after(settings, cpu_busy=cpu_busy),
        "ml_steps": _ML_STEPS,
        "batch": batch,
    }
    return list((await db.execute(_CANDIDATES, params)).scalars())


async def _idle_seconds(db: AsyncSession, run_id: str, clock: Clock) -> float | None:
    """Số giây lượt đã im, đọc lại dưới khoá; dòng ghim mất → `None`."""
    mark = (await db.execute(_IDLE_MARK, {"run_id": run_id})).scalar_one_or_none()
    return None if mark is None else (clock.now() - mark).total_seconds()


async def _resend(db: AsyncSession, run: RunRow, pins: RunPins, clock: Clock) -> bool:
    """Xếp lại bước `run.current_step` sau commit; bản vẽ không khớp lượt → `False` (đã `record_step`)."""
    if run.current_step == "preprocess":
        send_start_after_commit(db, run_id=run.id, upload_id=run.upload_id)
        return True
    if run.current_step == BUILD_STEP:
        return await queue_build(db, run, clock=clock)
    if run.current_step == "qualityCheck":
        payload = RunStepPayload(run_id=run.id)
        on_after_commit(db, lambda: send_task(QUALITY_TASK, payload))
        return True
    ctx = await load_run_context(db, run)
    if ctx is None:
        await record_step(
            db,
            run_id=run.id,
            step=run.current_step,
            status="failed",
            clock=clock,
            error_code=PIPELINE_RESULT_INVALID,
        )
        return False
    queue_infer(
        db,
        pins=pins,
        run_prefix=ctx.run_prefix,
        page_key=ctx.drawing.page_key,
        width_px=ctx.drawing.width_px,
        height_px=ctx.drawing.height_px,
        px_per_paper_mm=ctx.drawing.px_per_paper_mm,
        # UX41 B1: khoá cố định theo lượt; trang không có nét PDF thì object vắng và bước tường lùi về mặt nạ.
        vectors_key=f"{ctx.run_prefix}{PAGE_VECTORS_STEP}/{PAGE_VECTORS_NAME}",
        detect_stairs=await is_multistorey(db, run.floor_pk),
    )
    return True


async def _requeue_one(
    sessionmaker: async_sessionmaker[AsyncSession],
    run_id: str,
    clock: Clock,
    settings: StepsSettings,
    *,
    stalled_after: float | None = None,
) -> None:
    """Một giao dịch cho một lượt, rồi **luôn** chờ callback sau commit ([6] "khuôn").

    Thân nằm ở `_requeue_body` để mọi nhánh bỏ sớm vẫn rơi xuống `after_commit_idle`: nhánh hết
    trần hẹn một `Progress failed` qua `record_step`, mà không có `DB_AFTER_COMMIT_INLINE=1` thì
    `return` trong `async with` làm hàm lịch trả về trước khi sự kiện kịp phát.
    """
    async with session_scope(sessionmaker) as db:
        await _requeue_body(db, run_id, clock, settings, stalled_after=stalled_after)
    await after_commit_idle(db)


async def _fail(db: AsyncSession, run: RunRow, code: str, clock: Clock, *, idle: float) -> None:
    """Đánh hỏng bước đang dở của lượt với `code`, kèm một dòng log."""
    _log.info("sweep_run_failed", extra={"run_id": run.id, "step": run.current_step, "code": code, "idle_s": idle})
    await record_step(db, run_id=run.id, step=run.current_step, status="failed", clock=clock, error_code=code)


async def _requeue_body(
    db: AsyncSession, run_id: str, clock: Clock, settings: StepsSettings, *, stalled_after: float | None
) -> None:
    """Khoá lượt, kiểm lại mốc im dưới khoá, gửi lại bước hay đánh hỏng: worker ML chết, hết trần (không commit).

    `stalled_after` là ngưỡng im của lượt ở bước ML khi worker ML đã chết; `None` = worker còn sống.
    """
    run = await lock_run(db, run_id=run_id)
    if run is None:
        return
    pins = await load_pins(db, run_id, for_update=True)
    idle = None if pins is None else await _idle_seconds(db, run_id, clock)
    if pins is None or idle is None:
        return
    if run.current_step not in _ML_STEPS:
        stalled_after = None
    count = pins.step_requeue_count
    backoff = settings.PIPELINE_STEP_REQUEUE_AFTER_S * 2**count
    if idle < (backoff if stalled_after is None else stalled_after):
        _log.info("sweep_run_fresh", extra={"run_id": run_id, "idle_s": idle})
        return
    if stalled_after is not None:
        await _fail(db, run, PIPELINE_STALLED, clock, idle=idle)
        return
    if count >= settings.PIPELINE_STEP_REQUEUE_MAX:
        await _fail(db, run, PIPELINE_STEP_TIMEOUT, clock, idle=idle)
        return
    await set_step_requeue(db, run_id=run_id, count=count + 1)
    _log.info(
        "sweep_run_requeued",
        extra={"run_id": run_id, "step": run.current_step, "attempt": count + 1, "idle_s": idle},
    )
    if await _resend(db, run, pins, clock):
        await publish_progress_after_commit(db, run.upload_id)


async def run_stuck_pipeline_sweep(
    sessionmaker: async_sessionmaker[AsyncSession], broker: AsyncRedis, clock: Clock, *, batch: int
) -> None:
    """Gửi lại bước đang dở của lượt im quá ngưỡng; hết trần → `PIPELINE_STEP_TIMEOUT`; worker ML chết →
    `PIPELINE_STALLED` cho lượt ở bước ML.

    `broker` của người gọi không bị đóng ở đây (hàm lịch đóng nó sau lượt).
    """
    settings = get_steps_settings()
    cpu_length, ml_length = await asyncio.gather(_queue_length(broker, CPU_QUEUE), _queue_length(broker, ML_QUEUE))
    # `None` (không đọc được) tính là còn việc, và khi đó không hỏi worker: broker đang hỏng.
    ml_down = bool(ml_length) and await _ml_down(broker, clock)
    cpu_busy, ml_busy = cpu_length != 0, ml_length != 0 and not ml_down
    async with session_scope(sessionmaker) as db:
        run_ids = await _candidates(
            db, clock, settings, batch=batch, cpu_busy=cpu_busy, ml_busy=ml_busy, ml_down=ml_down
        )
    _log.info(
        "sweep_scan",
        extra={"found": len(run_ids), "cpu_busy": cpu_busy, "ml_busy": ml_busy, "ml_down": ml_down},
    )
    stalled_after = _stalled_after(settings, cpu_busy=cpu_busy) if ml_down else None
    for run_id in run_ids:
        await _requeue_one(sessionmaker, run_id, clock, settings, stalled_after=stalled_after)
