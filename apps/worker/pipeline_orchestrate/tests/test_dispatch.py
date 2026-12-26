"""`queue_infer` (B5-06a [6] "queue_infer", [8] mục `queue_infer`).

Redis thật (K23); thông điệp đọc bằng `LRANGE` qua `queued_payloads` vì không worker nào
nghe hàng `ml.infer` trong test (BE-00 §7 "Test task"). `on_after_commit` chạy tại chỗ khi
không có vòng sự kiện chờ callback lên lịch xong — ở đây gọi `after_commit_idle` sau `commit`
đúng khuôn `test_runs.py` của B2-04.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.worker.pipeline_orchestrate.dispatch import (
    DISPATCH_ORDER,
    INFER_TASKS,
    is_multistorey,
    queue_infer,
    storey_place,
)
from apps.worker.pipeline_orchestrate.keys import run_prefix
from apps.worker.pipeline_orchestrate.pins import RunPins
from apps.worker.pipeline_orchestrate.tests._helpers import LEVEL_ID, ML_QUEUE
from packages.core.clock import SystemClock
from packages.core.ids import new_id
from packages.db.hooks import after_commit_idle
from packages.messaging.redis import SyncRedis, broker_redis_sync
from packages.ml_contracts.families import MODEL_FAMILIES, ModelFamily
from packages.storage.keys import upload_page
from packages.testing.factories.auth import make_user
from packages.testing.factories.floors import make_floor
from packages.testing.factories.pipeline_orchestrate import classic_ref
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.messaging import queued_payloads


def _pins(*, run_id: str, used: dict[ModelFamily, str] | None = None) -> RunPins:
    """`RunPins` tối thiểu: ba họ cổ điển ghim, `used` theo tham số."""
    return RunPins(
        run_id=run_id,
        pinned={family: classic_ref(family) for family in MODEL_FAMILIES},
        used=used or {},
        persisted_revision=None,
        step_requeue_count=0,
    )


def _scene(run_id: str) -> tuple[str, str]:
    """`(run_prefix, page_key)` cùng dự án/tầng/lượt tải — `InferStepPayload` kiểm chéo hai khoá này."""
    clock = SystemClock()
    project_id, upload_id = new_id("prj", clock), new_id("upl", clock)
    prefix = run_prefix(project_id=project_id, level_id=LEVEL_ID, upload_id=upload_id, run_id=run_id)
    page_key = upload_page(project_id, LEVEL_ID, upload_id, 0)
    return prefix, page_key


@pytest.fixture
def broker(messaging_env: None) -> Iterator[SyncRedis]:
    """Client broker thật, hàng `ml.infer` sạch ở đầu và cuối test."""
    client = broker_redis_sync()
    client.delete(ML_QUEUE)
    yield client
    client.delete(ML_QUEUE)
    client.close()


async def test_queue_infer_sends_all_three_when_used_is_empty(db_session: AsyncSession, broker: SyncRedis) -> None:
    """`used` rỗng → ba thông điệp trên `ml.infer`, đúng `model`/`artifact_prefix`/`px_per_paper_mm`/`vectors_key`."""
    run_id = new_id("run", SystemClock())
    prefix, page_key = _scene(run_id)
    pins = _pins(run_id=run_id)
    vectors_key = f"{prefix}preprocess/vectors.json"
    queued = queue_infer(
        db_session,
        pins=pins,
        run_prefix=prefix,
        page_key=page_key,
        width_px=1600,
        height_px=1200,
        px_per_paper_mm=7.5,
        vectors_key=vectors_key,
    )
    assert set(queued) == set(MODEL_FAMILIES)
    await db_session.commit()
    await after_commit_idle(db_session)
    payloads = queued_payloads(broker, ML_QUEUE)
    assert len(payloads) == 3
    by_step = {item["step"]: item for item in payloads}
    for family in INFER_TASKS:
        item = by_step[family]
        assert item["artifact_prefix"] == f"{prefix}{family}/"
        assert item["px_per_paper_mm"] == 7.5
        assert item["vectors_key"] == vectors_key
        assert item["detect_stairs"] is False
        assert cast("dict[str, object]", item["model"])["family"] == family


def test_dispatch_order_covers_every_family_once() -> None:
    """Thứ tự gửi là một hoán vị của `MODEL_FAMILIES`: không họ nào bị bỏ hay gửi hai lần."""
    assert sorted(DISPATCH_ORDER) == sorted(MODEL_FAMILIES)
    assert len(set(DISPATCH_ORDER)) == len(DISPATCH_ORDER)


async def test_queue_infer_sends_longest_step_first(db_session: AsyncSession, broker: SyncRedis) -> None:
    """PERF-20: thông điệp vào hàng theo `DISPATCH_ORDER`, bước chữ (dài nhất) được lấy ra đầu tiên."""
    run_id = new_id("run", SystemClock())
    prefix, page_key = _scene(run_id)
    queue_infer(db_session, pins=_pins(run_id=run_id), run_prefix=prefix, page_key=page_key, width_px=16, height_px=12)
    await db_session.commit()
    await after_commit_idle(db_session)
    newest_first = [item["step"] for item in queued_payloads(broker, ML_QUEUE)]
    assert newest_first[::-1] == list(DISPATCH_ORDER)


async def test_queue_infer_skips_families_already_used(db_session: AsyncSession, broker: SyncRedis) -> None:
    """`used` có tường (`wallSegmentation`) → hai thông điệp, không `ml.infer.walls.segment`."""
    run_id = new_id("run", SystemClock())
    prefix, page_key = _scene(run_id)
    pins = _pins(run_id=run_id, used={"wallSegmentation": "classic"})
    queued = queue_infer(
        db_session,
        pins=pins,
        run_prefix=prefix,
        page_key=page_key,
        width_px=1600,
        height_px=1200,
    )
    assert "wallSegmentation" not in queued
    assert len(queued) == 2
    await db_session.commit()
    await after_commit_idle(db_session)
    payloads = queued_payloads(broker, ML_QUEUE)
    assert len(payloads) == 2
    assert all(item["step"] != "wallSegmentation" for item in payloads)
    assert all(item.get("vectors_key") is None for item in payloads)  # trang không phải PDF vector


async def test_queue_infer_rollback_leaves_queue_empty(db_session: AsyncSession, broker: SyncRedis) -> None:
    """Rollback sau `queue_infer` → không thông điệp nào tới hàng (J09)."""
    run_id = new_id("run", SystemClock())
    prefix, page_key = _scene(run_id)
    queue_infer(
        db_session,
        pins=_pins(run_id=run_id),
        run_prefix=prefix,
        page_key=page_key,
        width_px=1600,
        height_px=1200,
    )
    await db_session.rollback()
    await after_commit_idle(db_session)
    assert queued_payloads(broker, ML_QUEUE) == []


async def test_queue_infer_carries_detect_stairs(db_session: AsyncSession, broker: SyncRedis) -> None:
    """`detect_stairs=True` (dự án nhiều tầng, NHA-54) đi cùng mọi thông điệp của lượt."""
    run_id = new_id("run", SystemClock())
    prefix, page_key = _scene(run_id)
    queue_infer(
        db_session,
        pins=_pins(run_id=run_id),
        run_prefix=prefix,
        page_key=page_key,
        width_px=1600,
        height_px=1200,
        detect_stairs=True,
    )
    await db_session.commit()
    await after_commit_idle(db_session)
    payloads = queued_payloads(broker, ML_QUEUE)
    assert len(payloads) == 3
    assert all(item["detect_stairs"] is True for item in payloads)


@pytest.mark.parametrize(
    ("second", "expected"),
    [(None, False), ("live", True), ("section", False), ("deleted", False)],
)
async def test_is_multistorey_counts_live_non_section_floors(
    db_session: AsyncSession, second: str | None, expected: bool
) -> None:
    """Một tầng → không; thêm tầng sống → có; tầng thứ hai là mặt cắt hay đã xoá mềm → không (NHA-54)."""
    project = await make_project(db_session, owner=await make_user(db_session))
    first = await make_floor(db_session, project=project)
    if second is not None:
        other = await make_floor(db_session, project=project)
        other.is_section = second == "section"
        other.deleted_at = datetime(2026, 12, 1, tzinfo=UTC) if second == "deleted" else None
        await db_session.flush()
    assert await is_multistorey(db_session, first.pk) is expected


async def test_is_multistorey_unknown_floor_is_false(db_session: AsyncSession) -> None:
    """`floor_pk` không có dòng → không đếm được tầng nào → `False`, không ném."""
    assert await is_multistorey(db_session, -1) is False


async def test_storey_place_finds_the_ground_and_the_top_floor(db_session: AsyncSession) -> None:
    """Hầm cốt âm, trệt, tầng 2, mặt cắt cao hơn mọi tầng: trệt là cốt 0, trên cùng là tầng 2 (NO-1147, NO-1153)."""
    project = await make_project(db_session, owner=await make_user(db_session))
    floors = [await make_floor(db_session, project=project) for _ in range(4)]
    for floor, elevation in zip(floors, (3600, -3000, 0, 9000), strict=True):
        floor.elevation_mm = elevation
    floors[3].is_section = True
    await db_session.flush()
    places = [await storey_place(db_session, floor.pk) for floor in floors]
    assert places == [(False, True), (False, False), (True, False), (False, False)]


async def test_storey_place_of_a_single_or_unknown_floor_is_nowhere(db_session: AsyncSession) -> None:
    """Căn hộ một tầng, tầng không có dòng: không trệt, không trên cùng."""
    project = await make_project(db_session, owner=await make_user(db_session))
    only = await make_floor(db_session, project=project)
    assert await storey_place(db_session, only.pk) == (False, False)
    assert await storey_place(db_session, -1) == (False, False)
