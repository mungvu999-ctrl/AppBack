"""`state` (claim/finish/fail/supersede), ràng buộc bảng `model_exports` và payload task trên Postgres thật."""

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.model_export import state
from packages.core.clock import SystemClock
from packages.messaging.payloads.model_export import ModelExportPayload
from packages.testing.factories.auth import make_user
from packages.testing.factories.model_export import make_model_export
from packages.testing.factories.projects import make_project

CLOCK = SystemClock()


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


async def test_claim_then_finish__done_with_quality_once(db_session: AsyncSession) -> None:
    """queued → running → done có chất lượng; finish lặp → False, dòng giữ kết quả đầu."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p)

    assert await state.claim(db_session, row.id, CLOCK) == p
    assert await state.finish(db_session, row.id, CLOCK, quality="ready", report_summary={"counts": {}}, glb_bytes=5)
    assert not await state.finish(db_session, row.id, CLOCK, quality="blocked", report_summary={}, glb_bytes=5)
    await db_session.commit()
    assert await _status(db_session, row.id) == ("done", "ready", None)


async def test_claim__running_again_after_worker_death(db_session: AsyncSession) -> None:
    """Celery giao lại lượt `running` (worker chết giữa chừng) → nhận lại được; lượt đã xong → None."""
    p = await _project_id(db_session)
    running = await make_model_export(db_session, project_id=p, status="running")
    done = await make_model_export(db_session, project_id=p, status="done", quality="ready")

    assert await state.claim(db_session, running.id, CLOCK) == p
    assert await state.claim(db_session, done.id, CLOCK) is None


async def test_finish_after_superseded__no_op(db_session: AsyncSession) -> None:
    """Lượt bị `superseded` giữa chừng: finish → False, dòng không đổi; claim → None."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p, status="running")

    assert await state.supersede(db_session, p, CLOCK) == [row.id]
    assert not await state.finish(db_session, row.id, CLOCK, quality="ready", report_summary={}, glb_bytes=1)
    assert await state.claim(db_session, row.id, CLOCK) is None
    await db_session.commit()
    assert await _status(db_session, row.id) == ("superseded", None, None)


async def test_fail__only_declared_codes_and_only_once(db_session: AsyncSession) -> None:
    """fail chỉ nhận mã đã khai, finish chỉ nhận chất lượng đã khai; lượt đã kết thúc → False."""
    p = await _project_id(db_session)
    row = await make_model_export(db_session, project_id=p)

    with pytest.raises(ValueError, match="mã hỏng lạ"):
        await state.fail(db_session, row.id, "NOPE", CLOCK)
    with pytest.raises(ValueError, match="chất lượng lạ"):
        await state.finish(db_session, row.id, CLOCK, quality="nope", report_summary={}, glb_bytes=None)
    assert await state.fail(db_session, row.id, state.MODEL_EXPORT_TIMEOUT, CLOCK)
    assert not await state.fail(db_session, row.id, state.MODEL_EXPORT_FAILED, CLOCK)
    await db_session.commit()
    assert await _status(db_session, row.id) == ("failed", None, state.MODEL_EXPORT_TIMEOUT)


async def test_supersede__only_live_rows_of_that_project(db_session: AsyncSession) -> None:
    """Chỉ `queued|running` của đúng dự án bị thay; `done`, `failed` và dự án khác giữ nguyên; không gì → []."""
    p, other = await _project_id(db_session), await _project_id(db_session)
    queued = await make_model_export(db_session, project_id=p)
    running = await make_model_export(db_session, project_id=p, status="running")
    done = await make_model_export(db_session, project_id=p, status="done", quality="degraded")
    elsewhere = await make_model_export(db_session, project_id=other)

    assert sorted(await state.supersede(db_session, p, CLOCK)) == sorted([queued.id, running.id])
    assert await state.supersede(db_session, p, CLOCK) == []
    await db_session.commit()
    assert (await _status(db_session, done.id))[0] == "done"
    assert (await _status(db_session, elsewhere.id))[0] == "queued"


async def test_fingerprint_unique_while_live__superseded_frees_it(db_session: AsyncSession) -> None:
    """Chỉ mục partial: hai dòng sống cùng `(project_id, fingerprint)` → IntegrityError; dòng `superseded` thì không."""
    p = await _project_id(db_session)
    await make_model_export(db_session, project_id=p, fingerprint="fp-a", status="superseded")
    await make_model_export(db_session, project_id=p, fingerprint="fp-a")

    with pytest.raises(IntegrityError, match="uq_model_exports_fingerprint"):
        await make_model_export(db_session, project_id=p, fingerprint="fp-a", status="done", quality="ready")
    await db_session.rollback()


@pytest.mark.parametrize(("status", "quality"), [("paused", None), ("done", "perfect")], ids=["status", "quality"])
async def test_check_constraints__reject_unknown_values(
    db_session: AsyncSession, status: str, quality: str | None
) -> None:
    """CHECK `status`/`quality` chặn giá trị ngoài tập đã khai ngay ở DB."""
    p = await _project_id(db_session)

    with pytest.raises(IntegrityError, match=f"ck_model_exports_{'status' if quality is None else 'quality'}_values"):
        await make_model_export(db_session, project_id=p, status=status, quality=quality)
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
