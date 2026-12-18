"""Tác vụ của bộ hồ sơ: `drawing_set.analyze`, `drawing_set.publish` (K-32a PR(3)) và `drawing_set.roof_lines`
(NO-751) — J01, J03, J06, J09.

Postgres + kho local thật; gọi lõi `analyze_set`/`publish` với sessionmaker/kho của test (mẫu `run_design_concept`).
Thông điệp gửi sau commit bắt tại chỗ gửi (`DB_AFTER_COMMIT_INLINE=1`: callback chạy ngay trong commit), trừ J09
chạy broker thật. Kết quả đọc của worker `ml` được ghi tay vào kho đúng khoá nó sẽ ghi.
"""

import ctypes
import io
import logging
import math
from collections.abc import Coroutine
from typing import Any, Final

import cv2
import numpy as np
import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 5.14 không có py.typed
import pytest
from PIL import Image
from pydantic import BaseModel
from redis import Redis as SyncRedis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets import analysis, jobs
from apps.api.drawing_sets.jobs import EMPTY_TEXT_LAYER, analyze_set, fail_analysis, publish, send_analyze_after_commit
from apps.api.drawing_sets.set_schemas import VIEWS_MAX
from apps.api.drawing_sets.settings import get_drawing_set_settings
from apps.api.drawing_sets.tests._set_helpers import DEFAULT_QUEUE
from apps.api.drawing_sets.tests._set_helpers import broker as broker
from apps.api.drawings.schemas import CROP_MIN_AREA
from apps.api.drawings.tests._upload_helpers import pdf_bytes
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.errors import AppError
from packages.db.hooks import after_commit_idle
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.domain.drawing_set.set_analysis import VIEW_MIN_AREA, ViewGuess
from packages.domain.drawing_set.set_analysis import VIEWS_MAX as DOMAIN_VIEWS_MAX
from packages.messaging import PermanentError
from packages.messaging.payloads.drawing_sets import (
    DrawingSetAnalyzePayload,
    DrawingSetPublishPayload,
    DrawingSetRoofLinesPayload,
)
from packages.ml_contracts.artifacts import BoxPx, TextPx, text_from_json
from packages.ml_contracts.drawing_sets import READ_BUDGET_S, PageReadingDoc, ReadingBox, reading_to_json
from packages.storage.keys import drawing_set_original, drawing_set_page, drawing_set_page_text, drawing_set_reading
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawing_sets import make_drawing_set, make_set_file
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.clock import FakeClock
from packages.testing.fixtures.messaging import queued_payloads
from packages.vision.preprocess import RgbImage, VisionError, encode_png, load_raster
from packages.vision.preprocess.pdf_vector import PdfPageVectors, pdf_page_vectors
from packages.vision.preprocess.tests.synthetic import make_pdf, png_declaring, scan_ops

Maker = async_sessionmaker[AsyncSession]
Sent = list[tuple[str, dict[str, Any], float | None]]
PDF_PAGES: Final = 2
PAGE_W: Final = 2000
PAGE_H: Final = 1200
FULL: Final = {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 1.0, "height_ratio": 1.0}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    """Callback sau commit chạy ngay (như worker) và `send_task` của `jobs` ghi lại (tên, payload JSON, countdown)."""
    out: Sent = []

    def record(name: str, body: BaseModel, *, countdown: float | None = None) -> None:
        """Ghi một lần gửi."""
        out.append((name, body.model_dump(mode="json"), countdown))

    monkeypatch.setenv("DB_AFTER_COMMIT_INLINE", "1")
    monkeypatch.setattr(jobs, "send_task", record)
    return out


def _read_pages(sent: Sent) -> list[tuple[str, int]]:
    """`(file_id, page_index)` của lượt đọc duy nhất đã gửi."""
    (body,) = [b for name, b, _ in sent if name == "ml.infer.drawing_set.read"]
    return [(p["file_id"], p["page_index"]) for p in body["pages"]]


async def _analyzing_set(
    maker: Maker,
    storage: LocalDiskStorage,
    *,
    store: tuple[bool, bool] = (True, True),
    pdf: bytes | None = None,
    **overrides: object,
) -> tuple[str, str, list[str]]:
    """Bộ `analyzing` với PDF 2 trang (`pdf`, mặc định trang trắng) + PNG `complete`, gốc trong kho theo `store`
    (mỗi tệp một cờ).

    Trả `(project_id, set_id, [file_id PDF, file_id PNG])`.
    """
    real_png = encode_png(RgbImage(np.full((8, 8, 3), 255, dtype=np.uint8)))
    files = [("ho-so.pdf", pdf or pdf_bytes(PDF_PAGES), "pdf", PDF_PAGES), ("anh.png", real_png, "png", 1)]
    ids: list[str] = []
    async with maker() as db:
        project = await make_project(db, owner=await make_user(db))
        drawing_set = await make_drawing_set(db, project=project, **({"status": "analyzing"} | overrides))
        for ord_, ((name, data, kind, pages), keep) in enumerate(zip(files, store, strict=True)):
            file = await make_set_file(
                db,
                drawing_set=drawing_set,
                ord=ord_,
                file_name=name,
                status="complete",
                sniffed_kind=kind,
                page_count=pages,
                declared_size_bytes=len(data),
            )
            file.original_key = drawing_set_original(project.id, drawing_set.id, file.id, kind)
            ids.append(file.id)
            if keep:
                await storage.put(file.original_key, data, content_type="application/octet-stream", max_bytes=len(data))
        await db.commit()
        return project.id, drawing_set.id, ids


async def _state(maker: Maker, set_id: str) -> tuple[str, int, str | None, list[DrawingSetViewRow]]:
    """`(status, progress, errorCode, hình theo ord)` đọc lại bằng session mới."""
    async with maker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id))).scalar_one()
        stmt = select(DrawingSetViewRow).where(DrawingSetViewRow.set_id == set_id).order_by(DrawingSetViewRow.ord)
        views = list((await db.execute(stmt)).scalars().all())
    return row.status, row.progress_percent, row.error_code, views


def _text(value: str, x0: float, y0: float, x1: float, y1: float) -> TextPx:
    """Một dòng chữ OCR."""
    return TextPx(text=value, box=BoxPx(x_min=x0, y_min=y0, x_max=x1, y_max=y1), confidence=0.9)


def _two_views(left_title: str, right_title: str) -> PageReadingDoc:
    """Kết quả đọc một tờ hai hình (trái/phải), mỗi hình vài nhãn phòng và một tên lớn ở giữa dưới hình."""
    half = PAGE_W // 2
    texts: list[TextPx] = []
    for x0, title in ((0, left_title), (half, right_title)):
        texts += [_text(f"P{i}", x0 + 100 + 120 * i, 300, x0 + 150 + 120 * i, 330) for i in range(5)]
        texts.append(_text(title, x0 + 300, 1020, x0 + 700, 1100))
    boxes = (
        ReadingBox(x0=0, y0=0, x1=half, y1=PAGE_H, score=0.9),
        ReadingBox(x0=half, y0=0, x1=PAGE_W, y1=PAGE_H, score=0.9),
    )
    return PageReadingDoc(width_px=PAGE_W, height_px=PAGE_H, boxes=boxes, texts=tuple(texts), read=True)


async def _store_reading(
    storage: LocalDiskStorage, project_id: str, set_id: str, file_id: str, index: int, body: bytes
) -> None:
    """Ghi kết quả đọc một trang đúng khoá worker `ml` ghi."""
    key = drawing_set_reading(project_id, set_id, file_id, index)
    await storage.put(key, body, content_type="application/json", max_bytes=len(body))


# ---------------------------------------------------------------- drawing_set.analyze
async def test_analyze_drawing_set__J01(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """Ảnh PNG từng trang (3) trong kho, tiến độ 40 %, còn `analyzing`; đúng một lượt đọc với ba trang và model
    đọc chữ (cổ điển khi chưa kích hoạt bản nào)."""
    project_id, set_id, (pdf, png) = await _analyzing_set(db_sessionmaker, local_storage)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    status, progress, error, views = await _state(db_sessionmaker, set_id)
    assert (status, progress, error, views) == ("analyzing", jobs.READ_PROGRESS, None, [])
    for file_id, page in ((pdf, 0), (pdf, 1), (png, 0)):
        assert await local_storage.stat(drawing_set_page(project_id, set_id, file_id, page)) is not None
    safety, (name, body, countdown) = sent
    assert (name, countdown) == ("ml.infer.drawing_set.read", None)
    assert (body["project_id"], body["set_id"]) == (project_id, set_id)
    assert _read_pages(sent) == [(pdf, 0), (pdf, 1), (png, 0)]
    assert body["model"]["family"] == "dimensionReading"
    # NO-565: publish trễ gửi trước lượt đọc, hạn = ngân sách OCR + 2 phút, dưới mốc treo 15 phút.
    assert safety == ("drawing_set.publish", {"schema_version": 1, "set_id": set_id}, READ_BUDGET_S + 120)
    stall_s = get_drawing_set_settings().drawing_set_analysis_stall_s
    assert stall_s > jobs.PUBLISH_SAFETY_DELAY_S


async def test_analyze_drawing_set__J06(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """Bộ đã sang `review`, đã xoá mềm hay không có → no-op, không gửi gì."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage, status="review")
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is False
    _, deleted, _ = await _analyzing_set(db_sessionmaker, local_storage, deleted_at=fake_clock.now())
    assert await analyze_set(db_sessionmaker, local_storage, deleted, fake_clock) is False
    assert await analyze_set(db_sessionmaker, local_storage, "dws_" + "0" * 26, fake_clock) is False
    assert sent == []


async def test_analyze_broker_failure_raises_so_the_task_retries(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    sent: Sent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Broker hỏng lúc gửi lượt đọc → `DEPENDENCY_UNAVAILABLE` nổi lên (task thử lại, J02) thay vì bị callback sau
    commit nuốt; lượt thử lại trên bộ vẫn `analyzing` gửi đủ publish trễ + lượt đọc."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    broker_down = True

    def broker_down_for_read(name: str, body: BaseModel, *, countdown: float | None = None) -> None:
        """Publish trễ đi được, lượt đọc gặp broker hỏng khi `broker_down`; ghi như fixture `sent`."""
        if broker_down and name == "ml.infer.drawing_set.read":
            raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
        sent.append((name, body.model_dump(mode="json"), countdown))

    monkeypatch.setattr(jobs, "send_task", broker_down_for_read)
    with pytest.raises(AppError) as caught:
        await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock)
    assert caught.value.code is DEPENDENCY_UNAVAILABLE
    assert (await _state(db_sessionmaker, set_id))[:2] == ("analyzing", jobs.READ_PROGRESS)

    broker_down = False
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert [name for name, _, _ in sent] == ["drawing_set.publish", "drawing_set.publish", "ml.infer.drawing_set.read"]


async def test_analyze_skips_unreadable_file(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """Tệp gốc vắng (PDF) → bỏ trang của tệp đó, tệp còn lại (PNG) vẫn đi tiếp: lỗi một tệp không hỏng cả bộ."""
    _, set_id, (_, png) = await _analyzing_set(db_sessionmaker, local_storage, store=(False, True))
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert _read_pages(sent) == [(png, 0)]


async def test_analyze_skips_unrenderable_page(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """PDF hỏng (không dựng được trang nào) → chỉ ảnh PNG được đọc."""
    project_id, set_id, (pdf, png) = await _analyzing_set(db_sessionmaker, local_storage)
    key = drawing_set_original(project_id, set_id, pdf, "pdf")
    await local_storage.put(key, b"%PDF-1.4 rac %%EOF", content_type="application/pdf", max_bytes=64)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert _read_pages(sent) == [(png, 0)]


async def _object(storage: LocalDiskStorage, key: str) -> bytes | None:
    """Bytes của object nhỏ `key`, `None` khi vắng."""
    if await storage.stat(key) is None:
        return None
    return b"".join([chunk async for chunk in storage.open_read(key)])


async def test_analyze_stores_text_layer_only_for_pdf_pages_with_text(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """NHA-14: trang PDF có chữ thật → `texts/{i}.json` theo khung PNG của trang; PDF không chữ và ảnh PNG → lớp rỗng
    (BUG-30: worker `ml` không phân biệt được khoá vắng với khoá cấm, nên khoá luôn có)."""
    project_id, set_id, (pdf, png) = await _analyzing_set(db_sessionmaker, local_storage)
    plain = await _analyzing_set(db_sessionmaker, local_storage)
    vector = make_pdf(PDF_PAGES, ops=b"BT /F2 40 Tf 100 700 Td (+3.600) Tj ET\n")
    key = drawing_set_original(project_id, set_id, pdf, "pdf")
    await local_storage.put(key, vector, content_type="application/pdf", max_bytes=len(vector))
    for current in (set_id, plain[1]):
        assert await analyze_set(db_sessionmaker, local_storage, current, fake_clock) is True
    for page in range(PDF_PAGES):
        layer = await _object(local_storage, drawing_set_page_text(project_id, set_id, pdf, page))
        image = await _object(local_storage, drawing_set_page(project_id, set_id, pdf, page))
        assert layer is not None
        assert image is not None
        (item,) = text_from_json(layer).items
        with Image.open(io.BytesIO(image)) as rendered:
            width, height = rendered.size
        assert (item.text, item.confidence) == ("+3.600", 1.0)
        assert item.box.x_max <= width
        assert item.box.y_max <= height
    assert await _object(local_storage, drawing_set_page_text(project_id, set_id, png, 0)) == EMPTY_TEXT_LAYER
    plain_project, plain_set, (plain_pdf, _) = plain
    assert (
        await _object(local_storage, drawing_set_page_text(plain_project, plain_set, plain_pdf, 0)) == EMPTY_TEXT_LAYER
    )


async def test_reanalyze_without_text_layer_empties_stale_layer(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """Lượt phân tích lại mà trang không còn lớp chữ dùng được → `texts/{i}.json` cũ bị ghi đè bằng lớp rỗng: không
    bao giờ có lớp chữ cũ đi cặp với ảnh trang mới."""
    project_id, set_id, (pdf, _) = await _analyzing_set(db_sessionmaker, local_storage)
    key = drawing_set_original(project_id, set_id, pdf, "pdf")
    layer_key = drawing_set_page_text(project_id, set_id, pdf, 0)
    vector = make_pdf(PDF_PAGES, ops=b"BT /F2 40 Tf 100 700 Td (WC) Tj ET\n")
    for data, expected in ((vector, True), (pdf_bytes(PDF_PAGES), False)):
        await local_storage.put(key, data, content_type="application/pdf", max_bytes=len(data))
        assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
        assert (await _object(local_storage, layer_key) != EMPTY_TEXT_LAYER) is expected


@pytest.mark.parametrize("error", [VisionError("FILE_CORRUPT"), pdfium.PdfiumError("textpage")])
async def test_analyze_text_layer_failure_keeps_page_for_ocr(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    sent: Sent,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    """Trích lớp chữ hỏng (lỗi có mã, hay `PdfiumError` lọt ra) chỉ ghi log: trang vẫn có ảnh và vẫn vào lượt đọc
    (OCR) — không làm hỏng cả tác vụ phân tích."""

    def broken(data: bytes, page_index: int, width_px: int, height_px: int) -> None:
        """Bộ trích luôn hỏng."""
        raise error

    monkeypatch.setattr(jobs, "pdf_page_texts", broken)
    project_id, set_id, (pdf, png) = await _analyzing_set(db_sessionmaker, local_storage)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert _read_pages(sent) == [(pdf, 0), (pdf, 1), (png, 0)]
    assert await _object(local_storage, drawing_set_page_text(project_id, set_id, pdf, 0)) == EMPTY_TEXT_LAYER


async def test_analyze_stops_when_set_changed_midway(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    sent: Sent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bộ bị xoá mềm giữa lúc dựng trang → không xếp lượt đọc (người dùng đã "Bỏ bộ này")."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    real = jobs._write_pages

    async def delete_then_write(*args: Any) -> list[int]:
        """Xoá mềm bộ rồi dựng trang như thật."""
        async with db_sessionmaker() as db:
            row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id))).scalar_one()
            row.deleted_at = fake_clock.now()
            await db.commit()
        return await real(*args)

    monkeypatch.setattr(jobs, "_write_pages", delete_then_write)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is False
    assert sent == []


def test_render_page_downsamples_scan_over_decoder_default() -> None:
    """NO-567: tờ PNG 5832x7027 (~41 Mpx, khổ DS-391, hơn trần 40 Mpx của `load_raster`) được co về dưới
    `PAGE_MAX_PIXELS` giữ tỉ lệ thay vì `IMAGE_TOO_LARGE`; tờ khai quá `PAGE_DECODE_MAX_PIXELS` vẫn bị từ chối."""
    scan = Image.new("L", (5832, 7027), 255)
    scan.paste(0, (0, 3500, 5832, 3520))
    buffer = io.BytesIO()
    scan.save(buffer, format="PNG")
    with pytest.raises(VisionError, match="IMAGE_TOO_LARGE"):
        load_raster(buffer.getvalue())
    png, text_layer = jobs.render_page("png", buffer.getvalue(), 0, "dwf")
    assert text_layer is None
    with Image.open(io.BytesIO(png)) as page:
        width, height = page.size
    assert width * height <= jobs.PAGE_MAX_PIXELS
    assert width * height > 0.99 * jobs.PAGE_MAX_PIXELS
    assert abs(width / height - 5832 / 7027) < 0.001
    side = math.isqrt(jobs.PAGE_DECODE_MAX_PIXELS) + 1
    with pytest.raises(VisionError, match="IMAGE_TOO_LARGE"):
        jobs.render_page("png", png_declaring(side, side), 0, "dwf")


async def test_analyze_drawing_set__J03(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """Mọi tệp gốc vắng → `PermanentError` `DRAWING_SET_ANALYSIS_FAILED`; `fail_analysis` chốt (gọi lại không đổi)."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage, store=(False, False))
    with pytest.raises(PermanentError) as caught:
        await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock)
    assert caught.value.code == "DRAWING_SET_ANALYSIS_FAILED"
    await fail_analysis(db_sessionmaker, set_id)
    await fail_analysis(db_sessionmaker, set_id)
    assert (await _state(db_sessionmaker, set_id))[:3] == ("failed", 0, "DRAWING_SET_ANALYSIS_FAILED")
    assert sent == []


async def test_send_analyze_after_commit__J09(db_session: AsyncSession, broker: SyncRedis) -> None:
    """Giao dịch rollback → không gửi; commit → đúng một thông điệp `drawing_set.analyze` trên hàng `default`."""
    set_id = "dws_" + "1" * 26
    await db_session.execute(text("SELECT 1"))  # mở giao dịch: callback gắn với nó, rollback bỏ callback
    send_analyze_after_commit(db_session, set_id)
    await db_session.rollback()
    await after_commit_idle(db_session)
    assert queued_payloads(broker, DEFAULT_QUEUE) == []
    await db_session.execute(text("SELECT 1"))
    send_analyze_after_commit(db_session, set_id)
    await db_session.commit()
    await after_commit_idle(db_session)
    assert queued_payloads(broker, DEFAULT_QUEUE) == [DrawingSetAnalyzePayload(set_id=set_id).model_dump()]


# ---------------------------------------------------------------- drawing_set.publish
async def test_publish_drawing_set__J01(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Trang 0 của PDF là tờ hai mặt bằng (tầng 1, tầng 2) → hai hình `ai` mặt bằng, khung trái/phải, tầng 1/2, tên
    hình; trang không có kết quả → hình cả trang `NO_TEXT`. Bộ sang `review` 100 %, không hình nào có đích."""
    project_id, set_id, (pdf, png) = await _analyzing_set(db_sessionmaker, local_storage)
    body = reading_to_json(_two_views("MẶT BẰNG TẦNG 1", "MẶT BẰNG TẦNG 2"))
    await _store_reading(local_storage, project_id, set_id, pdf, 0, body)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    status, progress, error, views = await _state(db_sessionmaker, set_id)
    assert (status, progress, error) == ("review", 100, None)
    assert [(v.file_id, v.page_index, v.source) for v in views] == [
        (pdf, 0, "ai"),
        (pdf, 0, "ai"),
        (pdf, 1, "ai"),
        (png, 0, "ai"),
    ]
    left, right, unread, image = views
    assert (left.kind, left.storey_no, left.title_text) == ("plan", 1, "MẶT BẰNG TẦNG 1")
    assert (right.kind, right.storey_no) == ("plan", 2)
    assert left.crop == {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 0.5, "height_ratio": 1.0}
    assert right.crop["x_ratio"] == 0.5
    for view in (unread, image):
        assert (view.kind, view.kind_confidence, view.machine["questions"]) == ("other", 0.0, ["NO_TEXT"])
        assert view.crop == FULL
    assert all(v.target_mode is None for v in views)


async def test_publish_drawing_set__J06(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Giao lặp sau khi xong → no-op (không nhân đôi hình); bộ đã xoá mềm hay không có → no-op."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is False
    assert len((await _state(db_sessionmaker, set_id))[3]) == PDF_PAGES + 1
    _, deleted, _ = await _analyzing_set(db_sessionmaker, local_storage, deleted_at=fake_clock.now())
    assert await publish(db_sessionmaker, local_storage, deleted, fake_clock) is False
    assert await publish(db_sessionmaker, local_storage, "dws_" + "0" * 26, fake_clock) is False


async def test_safety_net_publish_after_read_finished_changes_nothing(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """NO-565: lượt đọc xong gửi publish (bộ sang `review`, hình có gợi ý); publish trễ tới sau → no-op, hình và
    trạng thái y nguyên (không ghi đè gợi ý, không nhân đôi hình)."""
    project_id, set_id, (pdf, _) = await _analyzing_set(db_sessionmaker, local_storage)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    body = reading_to_json(_two_views("MẶT BẰNG TẦNG 1", "MẶT BẰNG TẦNG 2"))
    await _store_reading(local_storage, project_id, set_id, pdf, 0, body)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    status, progress, _, views = await _state(db_sessionmaker, set_id)
    before = [(v.id, v.kind, v.storey_no, v.crop, v.machine) for v in views]
    assert (status, progress, len(before)) == ("review", 100, PDF_PAGES + 2)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is False
    status, progress, _, views = await _state(db_sessionmaker, set_id)
    assert (status, progress) == ("review", 100)
    assert [(v.id, v.kind, v.storey_no, v.crop, v.machine) for v in views] == before


async def test_safety_net_publish_when_read_lost_opens_review_without_suggestions(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, sent: Sent
) -> None:
    """NO-565/NO-547: lượt đọc mất hẳn (không kết quả đọc nào, không publish nào từ worker `ml`) → publish trễ đưa
    bộ đang kẹt `analyzing` ra màn duyệt: mỗi trang một hình cả trang `NO_TEXT`, không lỗi, không hình có đích."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    assert (await _state(db_sessionmaker, set_id))[:2] == ("analyzing", jobs.READ_PROGRESS)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    status, progress, error, views = await _state(db_sessionmaker, set_id)
    assert (status, progress, error, len(views)) == ("review", 100, None, PDF_PAGES + 1)
    for view in views:
        assert (view.kind, view.machine["questions"], view.crop, view.target_mode) == ("other", ["NO_TEXT"], FULL, None)


async def test_publish_drawing_set__J03(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task hết lần thử → `on_failed` chốt bộ `failed` `DRAWING_SET_ANALYSIS_FAILED` (J03)."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    pending: list[Coroutine[Any, Any, None]] = []

    class _Runner:
        """Giữ coroutine `on_failed` gửi cho vòng của worker để test tự chờ trên vòng của nó."""

        def run(self, coro: Coroutine[Any, Any, None]) -> None:
            """Ghi lại coroutine."""
            pending.append(coro)

    monkeypatch.setattr(jobs, "runner", _Runner)
    monkeypatch.setattr(jobs, "worker_sessionmaker", lambda: db_sessionmaker)
    jobs._on_failed(DrawingSetPublishPayload(set_id=set_id), "RETRY_EXHAUSTED")
    await pending[0]
    assert (await _state(db_sessionmaker, set_id))[:3] == ("failed", 0, "DRAWING_SET_ANALYSIS_FAILED")


async def test_publish_stops_when_set_changed_midway(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bộ bị xoá mềm trong lúc đọc kết quả → chặng ghi không ghi hình, bộ giữ nguyên."""
    _, set_id, _ = await _analyzing_set(db_sessionmaker, local_storage)
    real = analysis.page_readings

    async def delete_then_read(*args: Any) -> list[Any]:
        """Xoá mềm bộ rồi đọc như thật."""
        async with db_sessionmaker() as db:
            row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id))).scalar_one()
            row.deleted_at = fake_clock.now()
            await db.commit()
        return await real(*args)

    monkeypatch.setattr(analysis, "page_readings", delete_then_read)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is False
    assert (await _state(db_sessionmaker, set_id))[3] == []


async def test_publish_stores_the_set_unit_counts(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """NO-702: publish lưu bằng chứng hệ đơn vị đếm một lần trên chữ mọi trang (cả trang ghi chú không phải mặt bằng)
    vào `units_metric`/`units_imperial`, để đề xuất ngôi nhà dùng đúng quyết định của màn loại hình."""
    project_id, set_id, (pdf, _) = await _analyzing_set(db_sessionmaker, local_storage)
    await _store_reading(
        local_storage, project_id, set_id, pdf, 0, reading_to_json(_two_views("MB TẦNG 1", "MB TẦNG 2"))
    )
    feet = tuple(_text(text, 100, 100 + 60 * i, 300, 140 + 60 * i) for i, text in enumerate(("10'-6\"", "8'-0\"")))
    notes = PageReadingDoc(width_px=PAGE_W, height_px=PAGE_H, boxes=(), texts=feet, read=True)
    await _store_reading(local_storage, project_id, set_id, pdf, 1, reading_to_json(notes))
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id))).scalar_one()
    assert (row.units_metric, row.units_imperial) == (0, 2)


@pytest.mark.parametrize("body", [b"{rac", b'{"schema_version": 1}'])
async def test_publish_bad_reading_falls_back(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, body: bytes
) -> None:
    """Kết quả đọc hỏng hay sai hợp đồng (worker `ml` không được tin) → trang đó một hình cả trang `NO_TEXT`."""
    project_id, set_id, (pdf, _) = await _analyzing_set(db_sessionmaker, local_storage)
    await _store_reading(local_storage, project_id, set_id, pdf, 0, body)
    assert await publish(db_sessionmaker, local_storage, set_id, fake_clock) is True
    first = (await _state(db_sessionmaker, set_id))[3][0]
    assert (first.kind, first.machine["questions"], first.crop) == ("other", ["NO_TEXT"], FULL)


# ---------------------------------------------------------------- nét mái PDF vector (NHA-13)
ROOF_PAGE_PT: Final = (600.0, 400.0)
HIP_ROOF_PT: Final = (  # mái bốn mái 200 x 100 pt, toạ độ PDF (gốc dưới-trái)
    (200, 250, 400, 250),
    (400, 250, 400, 150),
    (400, 150, 200, 150),
    (200, 150, 200, 250),
    (200, 250, 250, 200),
    (200, 150, 250, 200),
    (400, 250, 350, 200),
    (400, 150, 350, 200),
    (250, 200, 350, 200),
)
ROOF_OPS: Final = b"".join(b"%g %g m %g %g l S\n" % line for line in HIP_ROOF_PT)
ROOF: Final = "MẶT BẰNG MÁI"


def _roof_reading() -> bytes:
    """Kết quả đọc một trang là một hình cả trang tên "MẶT BẰNG MÁI" (máy xếp `roof`)."""
    texts = (_text("i=30%", 400, 500, 500, 530), _text(ROOF, 300, 1020, 700, 1100))
    box = ReadingBox(x0=0, y0=0, x1=PAGE_W, y1=PAGE_H, score=0.9)
    return reading_to_json(PageReadingDoc(width_px=PAGE_W, height_px=PAGE_H, boxes=(box,), texts=texts, read=True))


async def _roof_set(
    maker: Maker,
    storage: LocalDiskStorage,
    clock: FakeClock,
    *,
    pdf: bytes | None = None,
    page0: bytes | None = None,
    **options: Any,
) -> list[DrawingSetViewRow]:
    """Bộ PDF (`pdf`, mặc định 2 trang vẽ mái bốn mái) + PNG; mọi trang đọc ra hình mái (trang 0 của PDF đọc ra `page0`
    nếu có); publish rồi trả các hình theo `ord`."""
    pdf = pdf or make_pdf(PDF_PAGES, size=ROOF_PAGE_PT, ops=ROOF_OPS)
    project_id, set_id, (pdf_id, png_id) = await _analyzing_set(maker, storage, pdf=pdf, **options)
    await _store_reading(storage, project_id, set_id, pdf_id, 0, page0 or _roof_reading())
    for file_id, index in ((pdf_id, 1), (png_id, 0)):
        await _store_reading(storage, project_id, set_id, file_id, index, _roof_reading())
    assert await publish(maker, storage, set_id, clock) is True
    return (await _state(maker, set_id))[3]


def _statuses(views: list[DrawingSetViewRow]) -> list[str]:
    """`roofLines.status` của từng hình."""
    return [v.machine["roofLines"]["status"] for v in views]


async def test_publish_reads_roof_lines_of_vector_pdf_roof_views(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Hình mái trên trang PDF vector → `roofLines` `ok` (4 hip, 1 nóc, gợi ý `hip`), cả hai trang của cùng tệp; hình
    mái trên ảnh PNG chưa có ảnh trang đã dựng → `missing`. Loại và câu hỏi của hình không đổi."""
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    first, second, _image = views
    assert [v.kind for v in views] == ["roof", "roof", "roof"]
    for view in (first, second):
        lines = view.machine["roofLines"]
        assert (lines["status"], lines["hint"], lines["hips"], lines["valleys"], lines["ridges"]) == (
            "ok",
            "hip",
            4,
            0,
            1,
        )
    assert _statuses(views) == ["ok", "ok", "missing"]


async def test_publish_opens_each_pdf_page_once(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hai hình mái trên cùng trang 0 → PDFium đọc nét trang đó **một** lần (không trích chữ), trang 1 một lần."""
    calls: list[tuple[int, bool]] = []
    real = pdf_page_vectors

    def counted(data: bytes, page_index: int, *, with_text: bool = True) -> PdfPageVectors:
        """Ghi lại lời gọi rồi đọc thật."""
        calls.append((page_index, with_text))
        return real(data, page_index, with_text=with_text)

    monkeypatch.setattr(analysis, "pdf_page_vectors", counted)
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock, page0=reading_to_json(_two_views(ROOF, ROOF)))
    assert [v.kind for v in views] == ["roof"] * 4
    assert calls == [(0, False), (1, False)]
    assert _statuses(views) == ["ok", "ok", "ok", "missing"]


@pytest.mark.parametrize(
    ("pdf", "expected"),
    [
        (make_pdf(PDF_PAGES, size=ROOF_PAGE_PT, ops=ROOF_OPS)[:20], ["error", "error"]),  # PDF cụt
        (make_pdf(1, size=ROOF_PAGE_PT, ops=ROOF_OPS), ["ok", "error"]),  # trang 1 ngoài khoảng
        (make_pdf(PDF_PAGES, size=ROOF_PAGE_PT, ops=scan_ops(ROOF_PAGE_PT) + ROOF_OPS), ["missing", "missing"]),
    ],
    ids=["truncated", "page-out-of-range", "scan"],
)
async def test_publish_roof_lines_real_failures_keep_the_view(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, pdf: bytes, expected: list[str]
) -> None:
    """PDF thật hỏng (cụt, trang khai trong DB vượt số trang thật) → `error`; trang quét chưa có ảnh trang đã dựng →
    `missing`. Hình mái vẫn ghi, bộ vẫn sang `review` (không giả lập lỗi)."""
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock, pdf=pdf)
    assert [v.kind for v in views] == ["roof", "roof", "roof"]
    assert _statuses(views) == [*expected, "missing"]


@pytest.mark.parametrize(
    "failure",
    [
        VisionError("FILE_CORRUPT"),
        ValueError("rác"),
        pdfium.PdfiumError("pdfium"),
        RuntimeError("pdfium"),
        OSError("pdfium"),
        ctypes.ArgumentError("ctypes"),
        FloatingPointError("numpy"),
    ],
    ids=["vision", "value", "pdfium", "runtime", "os", "ctypes", "arithmetic"],
)
async def test_publish_roof_lines_error_types_are_isolated(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
) -> None:
    """Mọi loại lỗi PDFium/ctypes/numpy khi dựng nét của hình → `status: error`, publish không hỏng."""

    def broken(*_args: object) -> None:
        """Thay `view_roof_lines`: ném `failure`."""
        raise failure

    monkeypatch.setattr(analysis, "view_roof_lines", broken)
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    assert _statuses(views) == ["error", "error", "missing"]


@pytest.mark.parametrize("too_small", [False, True], ids=["missing", "too-large"])
async def test_publish_roof_lines_original_missing_or_too_large(
    db_sessionmaker: Maker,
    local_storage: LocalDiskStorage,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    too_small: bool,
) -> None:
    """Tệp gốc PDF đã biến khỏi kho, hay vượt `ORIGINAL_MAX_BYTES` → `status: missing`, hình ghi như cũ."""
    if too_small:
        monkeypatch.setattr(analysis, "ORIGINAL_MAX_BYTES", 16)
    store = (True, True) if too_small else (False, True)
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock, store=store)
    assert _statuses(views) == ["missing", "missing", "missing"]


async def test_roof_lines_storage_error_propagates(
    local_storage: LocalDiskStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lỗi kho tạm thời (503) khi đọc tệp gốc lan ra như đã ghi: hàng đợi thử lại cả lượt publish, không thành
    `missing` (ghim hành vi đã ghi trong docstring)."""

    def unavailable(key: str, **_kwargs: object) -> None:
        """Kho không trả lời."""
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=1)

    monkeypatch.setattr(local_storage, "open_read", unavailable)
    guess = ViewGuess(0, (0.0, 0.0, 1.0, 1.0), "roof", 0.8)
    with pytest.raises(AppError) as caught:
        await analysis.with_roof_lines(local_storage, [guess], [("dsf_1", 0)], {"dsf_1": "k/ho-so.pdf"}, ("p", "s"))
    assert caught.value.code is DEPENDENCY_UNAVAILABLE


def _roof_page_png() -> bytes:
    """Ảnh trang PNG 1.200 x 800 vẽ mái bốn mái `HIP_ROOF_PT` gấp 2, nét dày 3 px, như ảnh trang bước phân tích dựng."""
    image = np.full((800, 1200), 255, dtype=np.uint8)
    for x0, y0, x1, y1 in HIP_ROOF_PT:
        cv2.line(image, (x0 * 2, y0 * 2), (x1 * 2, y1 * 2), 0, 3)
    return cv2.imencode(".png", image)[1].tobytes()


async def _page(storage: LocalDiskStorage, view: DrawingSetViewRow, project_id: str, data: bytes) -> None:
    """Ghi ảnh trang đã dựng của trang chứa `view` (như `drawing_set.analyze`)."""
    key = drawing_set_page(project_id, view.set_id, view.file_id, view.page_index)
    await storage.put(key, data, content_type="image/png", max_bytes=len(data))


@pytest.mark.parametrize(("page", "expected"), [(None, "ok"), (b"not a png", "error")], ids=["drawn", "corrupt"])
async def test_roof_lines_of_image_and_scan_pages_read_the_page_raster(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, page: bytes | None, expected: str
) -> None:
    """Tệp ảnh và trang PDF quét không có nét vector → đọc trên ảnh trang đã dựng: mái bốn mái vẽ trên ảnh → `ok`, gợi
    ý `hip` như bản vector; ảnh trang hỏng → `error`, hình vẫn ghi. Hai hình mái trên trang 0 dùng chung ảnh đã tải."""
    scan = make_pdf(PDF_PAGES, size=ROOF_PAGE_PT, ops=scan_ops(ROOF_PAGE_PT) + ROOF_OPS)
    two = reading_to_json(_two_views(ROOF, ROOF))
    views = await _roof_set(db_sessionmaker, local_storage, fake_clock, pdf=scan, page0=two)
    async with db_sessionmaker() as db:
        project_id = (await db.execute(select(DrawingSetRow.project_id))).scalars().one()
    for view in views:
        await _page(local_storage, view, project_id, page or _roof_page_png())
    await _forget_roof_lines(db_sessionmaker, [view.id for view in views])
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, views[0].set_id) == 4
    after = (await _state(db_sessionmaker, views[0].set_id))[3]
    assert _statuses(after) == [expected] * 4
    if expected == "ok":  # hai nửa trang 0 chỉ thấy nửa mái; trang 1 và ảnh PNG thấy trọn
        assert [v.machine["roofLines"]["hint"] for v in after[2:]] == ["hip", "hip"]


# ---------------------------------------------------------------- drawing_set.roof_lines (NO-751)
async def _forget_roof_lines(maker: Maker, view_ids: list[str]) -> None:
    """Bỏ `roofLines` của các hình (như N59 khi người duyệt xếp mái hay đổi vùng), giữ phần còn lại của `machine`."""
    async with maker() as db:
        for row in (await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.id.in_(view_ids)))).scalars():
            row.machine = {key: value for key, value in row.machine.items() if key != "roofLines"}
        await db.commit()


async def test_read_drawing_set_roof_lines__J01(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hình mái chưa có `roofLines` → việc nền đọc nét như publish (PDF vector `ok`, ảnh chưa dựng `missing`), chỉ mở
    trang của hình chờ đọc, giữ phần còn lại của `machine`; hình đã có nét không đọc lại."""
    first, second, image = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    kept = second.machine["roofLines"]
    await _forget_roof_lines(db_sessionmaker, [first.id, image.id])
    calls: list[int] = []
    real = pdf_page_vectors

    def counted(data: bytes, page_index: int, *, with_text: bool = True) -> PdfPageVectors:
        """Ghi lại trang được mở rồi đọc thật."""
        calls.append(page_index)
        return real(data, page_index, with_text=with_text)

    monkeypatch.setattr(analysis, "pdf_page_vectors", counted)
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 2
    views = (await _state(db_sessionmaker, first.set_id))[3]
    assert _statuses(views) == ["ok", "ok", "missing"]
    assert (views[0].machine["roofLines"]["hint"], views[1].machine["roofLines"]) == ("hip", kept)
    assert views[0].machine["questions"] == first.machine["questions"]
    assert calls == [0]


async def test_read_drawing_set_roof_lines__J06(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """Giao lặp sau khi đã ghi → không hình nào chờ, 0; bộ đã xoá mềm hay không có → 0, không ghi gì."""
    first, *_ = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    await _forget_roof_lines(db_sessionmaker, [first.id])
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 1
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 0
    await _forget_roof_lines(db_sessionmaker, [first.id])
    async with db_sessionmaker() as db:
        row = (await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == first.set_id))).scalar_one()
        row.deleted_at = fake_clock.now()
        await db.commit()
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 0
    assert "roofLines" not in (await _state(db_sessionmaker, first.set_id))[3][0].machine
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, "dws_" + "0" * 26) == 0


async def test_read_roof_lines_skips_views_changed_while_reading(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Người duyệt đổi khung hay loại của hình trong lúc việc nền đọc PDF → nét theo vùng cũ không được ghi (lượt N59
    đó tự xếp lượt đọc mới); hình không đổi vẫn ghi; bộ bị xoá mềm trước chặng ghi → không ghi gì."""
    first, second, image = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    await _forget_roof_lines(db_sessionmaker, [first.id, second.id, image.id])
    real = analysis._store_roof_lines

    async def edit_then_store(maker: Maker, set_id: str, read: Any) -> int:
        """Lượt N59 xen giữa: khung hình đầu đổi, hình thứ hai thôi là mái; rồi ghi như thật."""
        async with db_sessionmaker() as db:
            moved = (await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.id == first.id))).scalar_one()
            moved.crop = moved.crop | {"width_ratio": 0.5}
            plan = (await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.id == second.id))).scalar_one()
            plan.kind = "plan"
            await db.commit()
        return await real(maker, set_id, read)

    monkeypatch.setattr(analysis, "_store_roof_lines", edit_then_store)
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 1
    views = (await _state(db_sessionmaker, first.set_id))[3]
    assert [view.machine.get("roofLines", {}).get("status") for view in views] == [None, None, "missing"]


async def test_read_roof_lines_storage_error_propagates_for_retry(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lỗi kho tạm thời (503) khi đọc tệp gốc lan ra để hàng đợi thử lại (J02) và không ghi gì; kho lành thì lượt
    thử lại ghi được."""
    first, *_ = await _roof_set(db_sessionmaker, local_storage, fake_clock)
    await _forget_roof_lines(db_sessionmaker, [first.id])

    def unavailable(key: str, **_kwargs: object) -> None:
        """Kho không trả lời."""
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=1)

    with monkeypatch.context() as patched:
        patched.setattr(local_storage, "open_read", unavailable)
        with pytest.raises(AppError) as caught:
            await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id)
    assert caught.value.code is DEPENDENCY_UNAVAILABLE
    assert "roofLines" not in (await _state(db_sessionmaker, first.set_id))[3][0].machine
    assert await analysis.read_pending_roof_lines(db_sessionmaker, local_storage, first.set_id) == 1


def test_read_drawing_set_roof_lines__J03(caplog: pytest.LogCaptureFixture) -> None:
    """Hết lần thử → `on_failed` chỉ ghi log (nét mái chỉ để hiển thị; lượt N59 sau còn mái chờ đọc thì xếp lại)."""
    with caplog.at_level(logging.ERROR, logger="apps.api.drawing_sets.jobs"):
        jobs._on_roof_lines_failed(DrawingSetRoofLinesPayload(set_id="dws_" + "1" * 26), "RETRY_EXHAUSTED")
    assert [record.message for record in caplog.records] == ["drawing_set_review_roof_lines_failed"]


def test_view_min_area_matches_crop_rule() -> None:
    """Khung máy nhỏ nhất (gói domain) bằng trần `CropRect` của #5: khung máy luôn lưu lại được qua N59."""
    assert VIEW_MIN_AREA == CROP_MIN_AREA


def test_views_max_matches_replace_views_rule() -> None:
    """QA-08: trần số hình máy đề xuất cho cả bộ (gói domain) bằng trần `body.views` của N59 — bộ máy dựng luôn lưu lại
    được cả danh sách, không 422."""
    assert DOMAIN_VIEWS_MAX == VIEWS_MAX
