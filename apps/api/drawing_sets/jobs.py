"""Tác vụ phân tích bộ hồ sơ (K-32a PR(3)): `drawing_set.analyze` và `drawing_set.publish` (hàng `default`).

Worker nhập module này (`discover_jobs`), nên chỉ nhập `packages.*` và module không web của `apps.api` (không
`apps.api.core`, `fastapi`). Chuỗi ba task, session ngắn, không giữ kết nối khi chạm kho (K36):

1. `drawing_set.analyze`: đọc bộ `analyzing` chưa xoá và các tệp `complete` (vắng → no-op, J06); dựng từng trang
   thành PNG `…/files/{f}/pages/{i}.png` (ghi đè nên chạy lại an toàn); tệp gốc vắng hay một trang không dựng được
   chỉ bỏ trang đó, mọi trang hỏng → `DRAWING_SET_ANALYSIS_FAILED`; trang PDF có chữ thật còn được ghi lớp chữ
   `…/files/{f}/texts/{i}.json` (NHA-14) để worker `ml` khỏi OCR trang đó; xếp `ml.infer.drawing_set.read` sau commit
   (J09) với model đọc chữ đang kích hoạt, tiến độ 40 %, kèm một `drawing_set.publish` trễ `PUBLISH_SAFETY_DELAY_S`
   làm lưới an toàn (NO-565): lượt đọc mất hẳn (thông điệp mất, worker chết không qua `on_failed`) thì bộ vẫn ra
   màn duyệt không gợi ý thay vì nằm `analyzing` tới chốt treo 15 phút.
2. `ml.infer.drawing_set.read` (worker `ml`, `apps/ml/drawing_set_read`): tách khung + OCR, ghi kết quả từng trang.
3. `drawing_set.publish`: phân loại, đề xuất tầng, ghi hình `ai` (`analysis.py`), bộ sang `review`.

Máy chỉ đề xuất (loại, tên, tầng, câu hỏi); không hình nào có đích — người duyệt chọn ở N59 (K-32a §1).

Thêm lịch `drawing_set.assemble` (NHA-07a): mỗi phút ráp mái AI cho tầng của bộ đã xác nhận; lõi ở `assembly.py`.
Cùng lịch đó chồng các cặp tầng liền nhau và kiểm luật nhóm X (NHA-11a); lõi ở `stacking.py`. Sau cùng dựng mái
tầng thấp từ kết quả chồng tầng (NHA-12); lõi ở `lower_roofs.py`.

Thêm `drawing_set.roof_lines` (NO-751): N59 xếp sau commit khi còn hình mái chưa có `roofLines`; lõi ở `analysis.py`.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Final

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 5.14 không có py.typed
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.admin_ml_registry.registry import active_versions
from apps.api.drawing_sets.analysis import ORIGINAL_MAX_BYTES, publish_set, read_pending_roof_lines
from apps.api.drawing_sets.assembly import ASSEMBLE_EVERY, ASSEMBLE_TASK, assemble_sets
from apps.api.drawing_sets.errors import ANALYSIS_FAILED
from apps.api.drawing_sets.lower_roofs import roof_lower_floors
from apps.api.drawing_sets.stacking import stack_sets
from packages.core.clock import Clock, SystemClock
from packages.db.engine import session_scope, worker_sessionmaker
from packages.db.hooks import on_after_commit
from packages.db.models.drawing_sets import DrawingSetFileRow, DrawingSetRow
from packages.messaging import PermanentError, define_task, periodic, runner, send_task
from packages.messaging.payloads.drawing_sets import (
    DRAWING_SET_ANALYZE_TASK,
    DRAWING_SET_PUBLISH_TASK,
    DRAWING_SET_ROOF_LINES_TASK,
    DrawingSetAnalyzePayload,
    DrawingSetPublishPayload,
    DrawingSetRoofLinesPayload,
)
from packages.ml_contracts.artifacts import TextResult, text_to_json
from packages.ml_contracts.drawing_sets import DRAWING_SET_READ_TASK, READ_BUDGET_S, DrawingSetReadPayload, PageRef
from packages.storage.keys import drawing_set_page, drawing_set_page_text
from packages.storage.port import ObjectStorage, read_all_capped
from packages.storage.settings import open_worker_storage
from packages.vision.preprocess import (
    DEFAULT_MAX_PIXELS,
    RgbImage,
    VisionError,
    encode_png,
    load_raster_fit,
    render_pdf_page,
)
from packages.vision.preprocess.pdf_text import pdf_page_texts

_log: Final = logging.getLogger(__name__)

PAGE_MAX_PIXELS: Final = 24_000_000
"""Ảnh trang cho màn duyệt **và** OCR: 24 Mpx ≈ A1 ở 170 dpi. Đo trên 10 tờ DS- (khung đáp án): đúng loại 49/104 ở
16 Mpx, 57/104 ở cả khổ gốc ~25 Mpx; OCR 4-32 s/tờ ở 24 Mpx (`changes/K-32a.md`). Nâng thì ảnh màn duyệt nặng hơn
(đường nâng cấp: ảnh xem trước riêng cỡ nhỏ, NO-546)."""
PAGE_DECODE_MAX_PIXELS: Final = 2 * DEFAULT_MAX_PIXELS
"""Trần giải mã một tờ PNG/JPEG (80 Mpx, kiểm từ `w x h` ở đầu tệp trước khi giải mã — chặn bom nén): đủ A1 ở
300 dpi (~70 Mpx); lớn hơn vẫn `IMAGE_TOO_LARGE`. PNG giải mã đủ khổ nên đỉnh bộ nhớ ~ trần x số kênh (RGB ~240 MB)
trước khi co về `PAGE_MAX_PIXELS` (NO-567); dưới trần riêng của Pillow (~89 Mpx) nên không có cảnh báo bom."""
READ_PROGRESS: Final = 40
"""Tiến độ khi đã dựng xong trang và đang chờ worker `ml` đọc (N57 hiện cho người dùng)."""
TEXT_FAMILY: Final = "dimensionReading"
EMPTY_TEXT_LAYER: Final = text_to_json(TextResult(items=()))
"""Lớp chữ của trang không có chữ PDF (ảnh, trang quét): worker `ml` OCR như cũ. Ghi thay vì để vắng vì khoá `ml`
không có `s3:ListBucket`, nên GET một khoá vắng trả `AccessDenied` chứ không phải `NoSuchKey` — lỗi đó làm hỏng cả
lượt đọc và mọi trang thành "Khác · không đọc được chữ" (BUG-30)."""
PUBLISH_SAFETY_DELAY_S: Final = READ_BUDGET_S + 120.0
"""Hạn của `drawing_set.publish` trễ gửi kèm lượt đọc (NO-565): ngân sách OCR + 2 phút cho trang cuối và hàng chờ,
vẫn dưới mốc treo 15 phút (`drawing_set_analysis_stall_s`). Publish no-op khi bộ không còn `analyzing` (J06), nên
lượt đọc xong trước hạn thì thông điệp trễ không đổi gì; bộ chỉ vào `analyzing` một lần (N56), nên không có lượt
sau nào bị nó cắt ngang."""


@dataclass(frozen=True, slots=True)
class _File:
    """Ảnh chụp một tệp `complete` của bộ, đọc trước khi thả kết nối."""

    id: str
    sniffed_kind: str
    original_key: str
    page_count: int


class _UnreadableSetError(PermanentError):
    """Không trang nào của bộ dựng được: lượt phân tích không thể xong, thử lại vô ích."""


class _MissingOriginalError(Exception):
    """Tệp gốc vắng hay quá trần: bỏ các trang của tệp đó, các tệp khác vẫn đi tiếp."""


def send_analyze_after_commit(db: AsyncSession, set_id: str) -> None:
    """Xếp `drawing_set.analyze` cho `set_id` **sau** commit của `db` (K17, J09)."""
    payload = DrawingSetAnalyzePayload(set_id=set_id)
    on_after_commit(db, lambda: send_task(DRAWING_SET_ANALYZE_TASK, payload))


def send_roof_lines_after_commit(db: AsyncSession, set_id: str) -> None:
    """Xếp `drawing_set.roof_lines` cho `set_id` **sau** commit của `db` (K17, NO-751): rollback thì không gửi."""
    payload = DrawingSetRoofLinesPayload(set_id=set_id)
    on_after_commit(db, lambda: send_task(DRAWING_SET_ROOF_LINES_TASK, payload))


async def _snapshot(sessionmaker: async_sessionmaker[AsyncSession], set_id: str) -> tuple[str, list[_File]] | None:
    """`(project_id, tệp complete theo thứ tự)` của bộ còn `analyzing` và chưa xoá; khác → `None` (no-op)."""
    async with sessionmaker() as db:
        project_id = (
            await db.execute(
                select(DrawingSetRow.project_id).where(
                    DrawingSetRow.id == set_id, DrawingSetRow.status == "analyzing", DrawingSetRow.deleted_at.is_(None)
                )
            )
        ).scalar_one_or_none()
        if project_id is None:
            return None
        rows = (
            await db.execute(
                select(
                    DrawingSetFileRow.id,
                    DrawingSetFileRow.sniffed_kind,
                    DrawingSetFileRow.original_key,
                    DrawingSetFileRow.page_count,
                )
                .where(DrawingSetFileRow.set_id == set_id, DrawingSetFileRow.status == "complete")
                .order_by(DrawingSetFileRow.ord)
            )
        ).all()
    return project_id, [_File(*row) for row in rows]


def render_page(kind: str, data: bytes, index: int, file_id: str) -> tuple[bytes, bytes | None]:
    """`(PNG một trang ≤ PAGE_MAX_PIXELS, text.json lớp chữ PDF hay None)` (đồng bộ, PDFium/PIL — luồng phụ, R-23).

    Ảnh PNG/JPEG là một trang: nạp có giảm mẫu về trần trang (`load_raster_fit`, NO-567) — tờ quét lớn hơn trần
    trang, kể cả hơn 40 Mpx của #7 (DS-391 5832x7027), được co thay vì `IMAGE_TOO_LARGE`; chỉ tờ khai quá
    `PAGE_DECODE_MAX_PIXELS` mới bị từ chối. Ảnh không có lớp chữ. `file_id` chỉ để ghi log. Công khai vì thước
    Mức 3 (`tools/bench/muc3/readings.py`) dựng ảnh trang bằng đúng hàm này (NO-589).
    """
    image, text_layer = _raster_page(kind, data, index, file_id)
    return encode_png(image), text_layer


def _raster_page(kind: str, data: bytes, index: int, file_id: str) -> tuple[RgbImage, bytes | None]:
    """Nửa đầu của `render_page`: ảnh trang và lớp chữ (mọi lời gọi PDFium), chưa nén PNG."""
    if kind != "pdf":
        return load_raster_fit(data, max_pixels=PAGE_MAX_PIXELS, decode_max_pixels=PAGE_DECODE_MAX_PIXELS), None
    image = render_pdf_page(data, index, max_pixels=PAGE_MAX_PIXELS)
    return image, _text_layer(data, index, image.width_px, image.height_px, file_id)


def _text_layer(data: bytes, index: int, width_px: int, height_px: int, file_id: str) -> bytes | None:
    """`text.json` lớp chữ của trang PDF theo khung ảnh vừa dựng (NHA-14); không có lớp chữ dùng được → `None`.

    Trích hỏng không bao giờ làm hỏng trang (ảnh đã dựng được): lỗi có mã, sai hợp đồng hay `PdfiumError` lọt khỏi
    `_open_page` → ghi log kèm traceback rồi `None`, worker `ml` đọc trang đó bằng OCR như trước.
    """
    try:
        texts = pdf_page_texts(data, index, width_px, height_px)
    except (VisionError, ValueError, pdfium.PdfiumError) as exc:
        extra = {"file_id": file_id, "page": index, "error": str(exc)}
        _log.warning("drawing_set_page_text_failed", extra=extra, exc_info=True)
        return None
    return None if texts is None else text_to_json(TextResult(items=texts))


def _missing() -> Exception:
    """Ngoại lệ của `read_all_capped` khi tệp gốc biến mất khỏi kho sau N56 hay vượt trần."""
    return _MissingOriginalError()


async def _write_pages(storage: ObjectStorage, project_id: str, set_id: str, file: _File) -> list[int]:
    """Dựng và ghi ảnh (và lớp chữ PDF nếu có) từng trang của một tệp; trả chỉ số các trang đã ghi (tệp gốc vắng
    → `[]`, trang hỏng bị bỏ)."""
    try:
        data = await read_all_capped(
            storage, file.original_key, max_bytes=ORIGINAL_MAX_BYTES, too_large=_missing, on_missing=_missing
        )
    except _MissingOriginalError:
        _log.warning("drawing_set_original_missing", extra={"set_id": set_id, "file_id": file.id})
        return []
    order = iter(range(file.page_count if file.sniffed_kind == "pdf" else 1))

    def start(index: int | None) -> tuple[int, asyncio.Future[tuple[RgbImage, bytes | None]]] | None:
        """Bắt đầu dựng trang `index` ở luồng phụ (`None` → hết trang, không dựng gì)."""
        if index is None:
            return None
        return index, asyncio.ensure_future(asyncio.to_thread(_raster_page, file.sniffed_kind, data, index, file.id))

    # PERF: dựng trang k+1 (PDFium, vốn tuần tự dưới `PDF_LOCK`) chồng lên nén PNG + ghi kho của trang k — tối đa hai
    # trang trong tay. Trang k+1 chỉ bắt đầu khi trang k đã dựng xong (lỗi khác `VisionError` của trang k thì không
    # bắt đầu), và lỗi của trang k luôn nổi lên trước kết quả của k+1: đúng thứ tự lỗi và byte PNG của vòng tuần tự.
    written: list[int] = []
    pending = start(next(order, None))
    try:
        while pending is not None:
            index, rendering = pending
            try:
                image, text_layer = await rendering
            except VisionError as exc:
                _unrenderable(file.id, index, exc)
                pending = start(next(order, None))
                continue
            pending = start(next(order, None))
            try:
                png = await asyncio.to_thread(encode_png, image)
            except VisionError as exc:
                _unrenderable(file.id, index, exc)
                continue
            await _put_page(storage, project_id, set_id, file.id, index, png, text_layer)
            written.append(index)
    finally:
        if pending is not None:
            # Lỗi đang nổi lên (của trang trước) thắng: đợi trang đang dựng xong rồi bỏ kết quả hay lỗi của nó.
            await asyncio.gather(pending[1], return_exceptions=True)
    return written


def _unrenderable(file_id: str, index: int, exc: VisionError) -> None:
    """Log trang không dựng được (trang bị bỏ, các trang khác vẫn ghi)."""
    _log.warning("drawing_set_page_unrenderable", extra={"file_id": file_id, "page": index, "code": exc.code})


async def _put_page(
    storage: ObjectStorage, project_id: str, set_id: str, file_id: str, index: int, png: bytes, text_layer: bytes | None
) -> None:
    """Ghi PNG trang rồi lớp chữ của nó."""
    key = drawing_set_page(project_id, set_id, file_id, index)
    await storage.put(key, png, content_type="image/png", max_bytes=len(png))
    # Luôn ghi (ghi đè cả lớp chữ cũ của lượt phân tích lại): rỗng khi trang không có chữ PDF (BUG-30).
    layer = EMPTY_TEXT_LAYER if text_layer is None else text_layer
    text_key = drawing_set_page_text(project_id, set_id, file_id, index)
    await storage.put(text_key, layer, content_type="application/json", max_bytes=len(layer))


async def _queue_read(
    sessionmaker: async_sessionmaker[AsyncSession], project_id: str, set_id: str, pages: list[PageRef]
) -> bool:
    """Dưới khoá dòng bộ: còn `analyzing` thì đặt tiến độ `READ_PROGRESS`, commit, rồi xếp lượt đọc (J09).

    Gửi thẳng ngay sau commit chứ không qua `on_after_commit` (callback sau commit chỉ log lỗi): broker hỏng thì
    `send_task` ném `DEPENDENCY_UNAVAILABLE`, task thử lại (J02) và lượt sau dựng lại trang (ghi đè) rồi gửi lại; hết
    lượt thử thì `on_failed` chốt `failed` thay vì để bộ nằm `analyzing` tới chốt treo. Publish trễ gửi **trước**
    lượt đọc: gửi lượt đọc hỏng thì lượt thử lại gửi lại cả hai, publish trễ trùng chỉ là no-op (J06); thứ tự
    ngược lại thì lượt đọc có thể bị gửi hai lần.
    """
    async with session_scope(sessionmaker) as db:
        drawing_set = (
            await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id).with_for_update())
        ).scalar_one_or_none()
        if drawing_set is None or drawing_set.status != "analyzing" or drawing_set.deleted_at is not None:
            return False
        model = (await active_versions(db))[TEXT_FAMILY]
        payload = DrawingSetReadPayload(project_id=project_id, set_id=set_id, pages=tuple(pages), model=model)
        drawing_set.progress_percent = READ_PROGRESS
    await asyncio.to_thread(_send_read_with_safety_net, payload)
    return True


def _send_read_with_safety_net(payload: DrawingSetReadPayload) -> None:
    """Hẹn `drawing_set.publish` trễ (lưới an toàn NO-565) rồi gửi lượt đọc cho worker `ml`."""
    publish_payload = DrawingSetPublishPayload(set_id=payload.set_id)
    send_task(DRAWING_SET_PUBLISH_TASK, publish_payload, countdown=PUBLISH_SAFETY_DELAY_S)
    send_task(DRAWING_SET_READ_TASK, payload)


async def analyze_set(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, set_id: str, clock: Clock
) -> bool:
    """Lõi của `drawing_set.analyze` (tiêm được cho test); trả `True` khi đã xếp lượt đọc.

    Không trang nào dựng được → `_UnreadableSetError` (`DRAWING_SET_ANALYSIS_FAILED`). `clock` giữ chữ ký chung
    của các lõi task (không dùng ở chặng này).
    """
    snapshot = await _snapshot(sessionmaker, set_id)
    if snapshot is None:
        return False
    project_id, files = snapshot
    pages = [
        PageRef(file_id=file.id, page_index=index)
        for file in files
        for index in await _write_pages(storage, project_id, set_id, file)
    ]
    if not pages:
        raise _UnreadableSetError(ANALYSIS_FAILED)
    return await _queue_read(sessionmaker, project_id, set_id, pages)


async def publish(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, set_id: str, clock: Clock
) -> bool:
    """Lõi của `drawing_set.publish`: mọi trang của các tệp `complete` (kể cả trang không dựng được — hình cả trang
    không gợi ý) → hình máy đề xuất; trả `True` khi bộ đã sang `review`. Bộ không còn `analyzing` → no-op (J06)."""
    snapshot = await _snapshot(sessionmaker, set_id)
    if snapshot is None:
        return False
    project_id, files = snapshot
    pages = [(f.id, i) for f in files for i in range(f.page_count if f.sniffed_kind == "pdf" else 1)]
    pdf_keys = {f.id: f.original_key for f in files if f.sniffed_kind == "pdf"}
    return await publish_set(sessionmaker, storage, project_id, set_id, pages, clock, pdf_keys)


async def fail_analysis(sessionmaker: async_sessionmaker[AsyncSession], set_id: str) -> None:
    """Chốt `failed` `DRAWING_SET_ANALYSIS_FAILED` cho bộ còn `analyzing` (lượt hết lần thử hay lỗi vĩnh viễn)."""
    async with session_scope(sessionmaker) as db:
        drawing_set = (
            await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id).with_for_update())
        ).scalar_one_or_none()
        if drawing_set is not None and drawing_set.status == "analyzing":
            drawing_set.status, drawing_set.error_code = "failed", ANALYSIS_FAILED


def _on_failed(payload: DrawingSetAnalyzePayload | DrawingSetPublishPayload, code: str) -> None:
    """`on_failed` của hai task: mọi mã hỏng của khung → bộ `failed` `DRAWING_SET_ANALYSIS_FAILED` (J03)."""
    _log.error("drawing_set_analysis_failed", extra={"set_id": payload.set_id, "code": code})
    runner().run(fail_analysis(worker_sessionmaker(), payload.set_id))


@define_task(name=DRAWING_SET_ANALYZE_TASK, payload=DrawingSetAnalyzePayload, on_failed=_on_failed)
async def analyze_drawing_set(payload: DrawingSetAnalyzePayload) -> None:
    """Hàm task mỏng: dựng tài nguyên thật rồi gọi `analyze_set`."""
    clock = SystemClock()
    await analyze_set(worker_sessionmaker(), open_worker_storage(clock), payload.set_id, clock)


@define_task(name=DRAWING_SET_PUBLISH_TASK, payload=DrawingSetPublishPayload, on_failed=_on_failed)
async def publish_drawing_set(payload: DrawingSetPublishPayload) -> None:
    """Hàm task mỏng: dựng tài nguyên thật rồi gọi `publish`."""
    clock = SystemClock()
    await publish(worker_sessionmaker(), open_worker_storage(clock), payload.set_id, clock)


def _on_roof_lines_failed(payload: DrawingSetRoofLinesPayload, code: str) -> None:
    """`on_failed` của `drawing_set.roof_lines`: chỉ ghi log. Hình mái giữ nguyên không có `roofLines` (nét mái là tín
    hiệu hiển thị, không vào `readiness` hay ráp mái); lượt lưu N59 sau còn hình mái chờ đọc thì xếp lại."""
    _log.error("drawing_set_review_roof_lines_failed", extra={"set_id": payload.set_id, "code": code})


@define_task(name=DRAWING_SET_ROOF_LINES_TASK, payload=DrawingSetRoofLinesPayload, on_failed=_on_roof_lines_failed)
async def read_drawing_set_roof_lines(payload: DrawingSetRoofLinesPayload) -> None:
    """Hàm task mỏng: dựng tài nguyên thật rồi gọi `read_pending_roof_lines`."""
    await read_pending_roof_lines(worker_sessionmaker(), open_worker_storage(SystemClock()), payload.set_id)


@periodic(ASSEMBLE_TASK, every=ASSEMBLE_EVERY)
async def assemble_drawing_sets() -> None:
    """Hàm lịch `drawing_set.assemble`: ráp mái, chồng tầng (NHA-11a), rồi mái tầng thấp (NHA-12); chỉ ghi log khi có
    tầng/cặp được xét.

    Chồng tầng chạy sau mái: lỗi của nó không chặn mái của chu kỳ này, và mái ghi xong trước nên `revision` nó lưu đã
    tính cả lượt ghi mái. Mái tầng thấp chạy sau cùng vì đọc kết quả chồng tầng vừa lưu. Lỗi của một bước không bỏ
    đói bước sau (`finally`, review PR 147 finding 1): bước sau vẫn chạy, rồi lỗi nổi lên (R-16).
    """
    sessionmaker = worker_sessionmaker()
    try:
        done = await assemble_sets(sessionmaker, SystemClock())
        if done:
            _log.info("drawing_sets_assembled", extra={"floors": dict(done)})
    finally:
        try:
            stacked = await stack_sets(sessionmaker)
            if stacked:
                _log.info("drawing_sets_stacked", extra={"pairs": dict(stacked)})
        finally:
            lowered = await roof_lower_floors(sessionmaker, SystemClock())
            if lowered:
                _log.info("drawing_sets_lower_roofs", extra={"floors": dict(lowered)})
