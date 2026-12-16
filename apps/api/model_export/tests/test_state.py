"""`state` (claim/finish/fail/supersede), ràng buộc bảng `model_exports` và payload task trên Postgres thật."""

import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Final

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.model_export import state
from packages.messaging.payloads.model_export import ModelExportPayload
from packages.testing.boundary import WORKER_BLOCKED
from packages.testing.factories.auth import make_user
from packages.testing.factories.model_export import make_model_export
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.clock import FakeClock

REPO_ROOT: Final = Path(__file__).resolve().parents[4]


async def _project_id(db: AsyncSession) -> str:
    """Dự án mới đã commit."""
    project = await make_project(db, owner=await make_user(db))
    await db.commit()
    return project.id


async def _status(db: AsyncSession, export_id: str) -> tuple[str, str | None, str | None]:
    """(status, quality, failure_code) đọc lại từ DB."""
    row = (
        await db.execute(
            text("SELECT status, quality, failure_code FROM model_exports WHERE id = :id"), {"id": export_id}
        )
    ).one()
    return row.status, row.quality, row.failure_code


async def _times(db: AsyncSession, export_id: str) -> tuple[object, object, object]:
    """(started_at, ended_at, updated_at) đọc lại từ DB."""
    row = (
        await db.execute(
            text("SELECT started_at, ended_at, updated_at FROM model_exports WHERE id = :id"), {"id": export_id}
        )
    ).one()
    return row.started_at, row.ended_at, row.updated_at


async def test_claim_then_finish__done_with_quality_once(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """queued → running (`started_at`) → done (`ended_at`) có chất lượng; finish lặp → False, giữ kết quả đầu."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p)
    started = fake_clock.now()

    assert await state.claim(db_session, row.id, fake_clock) == p
    fake_clock.advance(timedelta(seconds=40))
    ended = fake_clock.now()
    assert await state.finish(
        db_session, row.id, fake_clock, quality="ready", report_summary={"counts": {}}, glb_bytes=5
    )
    fake_clock.advance(timedelta(seconds=1))
    assert not await state.finish(db_session, row.id, fake_clock, quality="blocked", report_summary={}, glb_bytes=5)
    await db_session.commit()
    assert await _status(db_session, row.id) == ("done", "ready", None)
    assert await _times(db_session, row.id) == (started, ended, ended)


async def test_claim__running_again_after_worker_death(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Celery giao lại lượt `running` (worker chết giữa chừng) → nhận lại, đặt lại `started_at`; lượt xong → None."""
    p = await _project_id(db_session)
    running = await make_model_export(db_session, project_id=p, status="running")
    done = await make_model_export(db_session, project_id=p, status="done", quality="ready")

    assert await state.claim(db_session, running.id, fake_clock) == p
    assert await state.claim(db_session, done.id, fake_clock) is None
    await db_session.commit()
    assert (await _times(db_session, running.id))[0] == fake_clock.now()


async def test_finish_after_superseded__no_op(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lượt bị `superseded` giữa chừng: finish → False, dòng không đổi; claim → None."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p, status="running")

    assert await state.supersede(db_session, p, fake_clock) == [row.id]
    assert not await state.finish(db_session, row.id, fake_clock, quality="ready", report_summary={}, glb_bytes=1)
    assert await state.claim(db_session, row.id, fake_clock) is None
    await db_session.commit()
    assert await _status(db_session, row.id) == ("superseded", None, None)


async def test_fail__only_declared_codes_and_only_once(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """fail chỉ nhận mã đã khai, finish chỉ nhận chất lượng đã khai; lượt đã kết thúc → False."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p)

    with pytest.raises(ValueError, match="mã hỏng lạ"):
        await state.fail(db_session, row.id, "NOPE", fake_clock)
    with pytest.raises(ValueError, match="chất lượng lạ"):
        await state.finish(db_session, row.id, fake_clock, quality="nope", report_summary={}, glb_bytes=None)
    assert await state.fail(db_session, row.id, state.MODEL_EXPORT_TIMEOUT, fake_clock)
    assert not await state.fail(db_session, row.id, state.MODEL_EXPORT_FAILED, fake_clock)
    await db_session.commit()
    assert await _status(db_session, row.id) == ("failed", None, state.MODEL_EXPORT_TIMEOUT)
    assert (await _times(db_session, row.id))[1] == fake_clock.now()


async def test_supersede__only_live_rows_of_that_project(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Chỉ `queued|running` của đúng dự án bị thay; `done`, `failed` và dự án khác giữ nguyên; không gì → []."""
    p, other = await _project_id(db_session), await _project_id(db_session)
    queued = await make_model_export(db_session, project_id=p)
    running = await make_model_export(db_session, project_id=p, status="running")
    done = await make_model_export(db_session, project_id=p, status="done", quality="degraded")
    elsewhere = await make_model_export(db_session, project_id=other)

    assert sorted(await state.supersede(db_session, p, fake_clock)) == sorted([queued.id, running.id])
    assert await state.supersede(db_session, p, fake_clock) == []
    await db_session.commit()
    assert (await _status(db_session, done.id))[0] == "done"
    assert (await _status(db_session, elsewhere.id))[0] == "queued"


async def test_fingerprint_unique_while_live__superseded_failed_free_it(db_session: AsyncSession) -> None:
    """Chỉ mục partial: hai dòng sống cùng dấu vân → IntegrityError; `superseded`/`failed` không tính."""
    p = await _project_id(db_session)
    await make_model_export(db_session, project_id=p, fingerprint="fp-a", status="superseded")
    await make_model_export(db_session, project_id=p, fingerprint="fp-a", status="failed")
    await make_model_export(db_session, project_id=p, fingerprint="fp-a")

    with pytest.raises(IntegrityError, match="uq_model_exports_fingerprint"):
        await make_model_export(db_session, project_id=p, fingerprint="fp-a", status="done", quality="ready")
    await db_session.rollback()


@pytest.mark.parametrize(
    ("status", "quality", "check"),
    [
        ("paused", None, "status_values"),
        ("done", "perfect", "quality_values"),
        ("queued", "ready", "quality_iff_done"),
        ("failed", "degraded", "quality_iff_done"),
    ],
)
async def test_check_constraints__reject_bad_status_quality(
    db_session: AsyncSession, status: str, quality: str | None, check: str
) -> None:
    """CHECK chặn ngay ở DB: trạng thái/chất lượng ngoài tập đã khai, và chất lượng trên lượt chưa `done`."""
    p = await _project_id(db_session)

    with pytest.raises(IntegrityError, match=f"ck_model_exports_{check}"):
        await make_model_export(db_session, project_id=p, status=status, quality=quality)
    await db_session.rollback()


async def test_check_constraints__done_requires_quality(db_session: AsyncSession) -> None:
    """Lượt `done` bị xoá chất lượng (factory luôn điền `ready`, nên đi bằng UPDATE thô) → CHECK `quality_iff_done`."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p, status="done", quality="ready")

    with pytest.raises(IntegrityError, match="ck_model_exports_quality_iff_done"):
        await db_session.execute(text("UPDATE model_exports SET quality = NULL WHERE id = :id"), {"id": row.id})
    await db_session.rollback()


@pytest.mark.parametrize("export_id", ["bak_01ARZ3NDEKTSV4RRFFQ69G5FJC", "mex_short", ""])
def test_payload__rejects_non_export_id(export_id: str) -> None:
    """Payload task chỉ nhận id `mex_` + ULID (biên hàng đợi, R-17)."""
    with pytest.raises(ValidationError, match="mex_"):
        ModelExportPayload(export_id=export_id)


def test_payload__accepts_export_id() -> None:
    """Id đúng mẫu đi qua nguyên vẹn, `schema_version` mặc định 1."""
    payload = ModelExportPayload(export_id="mex_01ARZ3NDEKTSV4RRFFQ69G5FNF")
    assert (payload.export_id, payload.schema_version) == ("mex_01ARZ3NDEKTSV4RRFFQ69G5FNF", 1)


@pytest.mark.parametrize("module", ["apps.api.model_export.state", "apps.api.model_export.jobs"])
def test_state_imports_without_web_or_crypto_packages(module: str) -> None:
    """`state` (worker nhập) và `jobs` (beat nhập, kéo `settings`) nạp được khi gói web/crypto bị chặn, và không
    kéo `apps.api.core`."""
    blocked = "; ".join(f"sys.modules[{name!r}] = None" for name in WORKER_BLOCKED)
    check = "assert not [m for m in sys.modules if m.startswith('apps.api.core')]"
    result = subprocess.run(  # noqa: S603 — trình thông dịch của chính tiến trình test, mã cố định
        [sys.executable, "-c", f"import sys; {blocked}; import {module}; {check}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120.0,
    )

    assert result.returncode == 0, result.stderr
