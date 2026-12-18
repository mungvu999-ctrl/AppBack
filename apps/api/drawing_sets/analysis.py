"""Chặng cuối của lượt phân tích bộ hồ sơ (`drawing_set.publish`, K-32a PR(3)): kết quả đọc → hình `ai`.

Đọc `PageReadingDoc` worker `ml` ghi cho từng trang (có trần byte, kiểm hợp đồng — worker `ml` không được tin),
gọi `packages.domain.drawing_set.set_analysis.solve_set` (loại K-14, tên, tầng của cả bộ, khung tên K-65), thêm
nét mái đọc từ PDF vector (hay ảnh trang) cho hình mái (NHA-13, `machine.roofLines`), rồi dưới khoá dòng bộ thay mọi
hình bằng hình máy đề xuất và chuyển bộ sang `review`. Trang thiếu/hỏng kết quả → một hình cả trang `other` +
`NO_TEXT` (như bản tạm PR(2)): lỗi một trang không làm hỏng cả bộ.

Cũng là lõi của `drawing_set.roof_lines` (NO-751, `read_pending_roof_lines`): nét mái cho hình người duyệt vừa xếp
mái hay đổi vùng ở N59, đọc sau commit thay vì trên đường request.

Worker nhập module này qua `jobs.py`, nên chỉ nhập `packages.*` (không `fastapi`, không `apps.api.core`).
"""

import asyncio
import ctypes
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Final, NamedTuple

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 5.14 không có py.typed
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packages.core.clock import Clock
from packages.core.ids import new_id
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetFileRow, DrawingSetRow, DrawingSetViewRow
from packages.domain.drawing_set.building import UnitCounts
from packages.domain.drawing_set.set_analysis import PageReading, Text, ViewGuess, solve_set
from packages.ml_contracts.artifacts import ARTIFACT_JSON_MAX_BYTES
from packages.ml_contracts.drawing_sets import PageReadingDoc, reading_from_json
from packages.storage.keys import drawing_set_page, drawing_set_reading
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.preprocess import VisionError
from packages.vision.preprocess.pdf_vector import PdfPageVectors, pdf_page_vectors
from packages.vision.roofs.lines import raster_roof_lines, view_roof_lines

_log: Final = logging.getLogger(__name__)

UNREAD_PAGE: Final = PageReading((1, 1), read=False)
"""Trang không có kết quả đọc dùng được: một hình cả trang, không chữ."""
CROP_DIGITS: Final = 6
ORIGINAL_MAX_BYTES: Final = 100 * 1024 * 1024
"""Trần byte đọc một tệp gốc (= `UPLOAD_MAX_BYTES` mặc định; N54 đã chặn tệp lớn hơn)."""
_ROOF_ERRORS: Final = (
    VisionError,
    ValueError,
    pdfium.PdfiumError,
    RuntimeError,
    OSError,
    ctypes.ArgumentError,
    ArithmeticError,
)
"""Lỗi trích nét mái được nuốt (ghi log, `status: error`): mã lỗi ảnh, PDFium/ctypes khi duyệt trang, numpy. Không có
`MemoryError` và không `Exception` trần: lỗi lập trình phải nổi lên."""


class _NoReadingError(Exception):
    """Kết quả đọc vắng hay quá trần: trang đó dùng `UNREAD_PAGE`."""


def _no_reading() -> Exception:
    """Ngoại lệ của `read_all_capped` khi kết quả đọc vắng hay vượt trần."""
    return _NoReadingError()


def reading_to_domain(doc: PageReadingDoc) -> PageReading:
    """Kết quả đọc trên kho → đầu vào của gói domain (toạ độ điểm ảnh trang).

    Công khai vì thước Mức 3 (`tools/bench/muc3/predict.py`) đổi đệm đọc trang bằng đúng hàm này (NO-589).
    """
    return PageReading(
        size=(doc.width_px, doc.height_px),
        boxes=tuple(((b.x0, b.y0, b.x1, b.y1), b.score) for b in doc.boxes),
        texts=tuple(
            Text(t.text, (t.box.x_min, t.box.y_min, t.box.x_max, t.box.y_max), t.confidence) for t in doc.texts
        ),
        read=doc.read,
    )


async def _reading(storage: ObjectStorage, key: str) -> PageReading:
    """Kết quả đọc một trang; vắng, quá trần hay sai hợp đồng → `UNREAD_PAGE` (ghi log). Lỗi kho tạm thời lan ra."""
    try:
        data = await read_all_capped(
            storage, key, max_bytes=ARTIFACT_JSON_MAX_BYTES, too_large=_no_reading, on_missing=_no_reading
        )
        return reading_to_domain(reading_from_json(data))
    except (_NoReadingError, ValueError) as exc:
        _log.warning("drawing_set_reading_unusable", extra={"key": key, "error": type(exc).__name__})
        return UNREAD_PAGE


async def page_readings(
    storage: ObjectStorage, project_id: str, set_id: str, pages: Sequence[tuple[str, int]]
) -> list[PageReading]:
    """Kết quả đọc của mọi trang `(file_id, page_index)`, cùng thứ tự.

    Đọc tuần tự (≤ 40 trang, kho không có đọc lô) trong việc nền — không phải N+1 của request (R-20).
    """
    return [await _reading(storage, drawing_set_reading(project_id, set_id, f, i)) for f, i in pages]


async def _original(storage: ObjectStorage, key: str) -> bytes | None:
    """Tệp gốc PDF hay ảnh trang đã dựng để đọc nét mái; vắng hay quá trần → `None` (ghi log, `status: missing`). Lỗi
    kho tạm thời lan ra."""
    try:
        return await read_all_capped(
            storage, key, max_bytes=ORIGINAL_MAX_BYTES, too_large=_no_reading, on_missing=_no_reading
        )
    except _NoReadingError:
        _log.warning("drawing_set_roof_original_missing", extra={"key": key})
        return None


async def _guarded[**P, T](
    file_id: str, page_index: int, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T | None:
    """`func` ở luồng phụ (PDFium/numpy, R-23); hỏng → log kèm traceback rồi `None`: nét mái là tín hiệu nội bộ, không
    được làm hỏng publish. Bắt đúng các lỗi PDFium/ctypes/numpy có thể ném; `MemoryError` và lỗi lạ vẫn lan ra."""
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except _ROOF_ERRORS as exc:
        extra = {"file_id": file_id, "page": page_index, "error": repr(exc)}
        _log.warning("drawing_set_roof_lines_failed", extra=extra, exc_info=True)
        return None


class _RoofReader:
    """Đọc `roofLines` từng hình mái; giữ **một** tệp gốc (≤ `ORIGINAL_MAX_BYTES`), **một** trang vector và **một** ảnh
    trang trong bộ nhớ mỗi lúc. Đề xuất theo thứ tự trang, trang theo thứ tự tệp, nên mỗi tệp đọc một lần, mỗi trang
    mở PDFium hay tải ảnh một lần dù có nhiều hình mái; lỗi cũng được nhớ (không mở lại trang hỏng).

    Tệp ảnh và trang PDF quét không có nét vector: đọc trên ảnh trang tác vụ phân tích đã dựng (`drawing_set_page`).
    """

    def __init__(self, storage: ObjectStorage, pdf_keys: Mapping[str, str], project_id: str, set_id: str) -> None:
        """Bộ đọc rỗng cho các tệp PDF `pdf_keys` (mã tệp → khoá gốc) của bộ `set_id` trong dự án `project_id`."""
        self._storage, self._pdf_keys = storage, pdf_keys
        self._project_id, self._set_id = project_id, set_id
        self._file: tuple[str, bytes | None] = ("", None)
        self._page: tuple[tuple[str, int], PdfPageVectors | None] = (("", -1), None)
        self._png: tuple[tuple[str, int], bytes | None] = (("", -1), None)

    async def _data(self, file_id: str) -> bytes | None:
        """Tệp gốc của `file_id` (đọc lại chỉ khi đổi tệp)."""
        if self._file[0] != file_id:
            self._file = (file_id, await _original(self._storage, self._pdf_keys[file_id]))
        return self._file[1]

    async def _vectors(self, data: bytes, file_id: str, page_index: int) -> PdfPageVectors | None:
        """Nét của trang (không trích chữ), mở PDFium lại chỉ khi đổi trang; hỏng → `None`."""
        if self._page[0] != (file_id, page_index):
            vectors = await _guarded(file_id, page_index, pdf_page_vectors, data, page_index, with_text=False)
            self._page = ((file_id, page_index), vectors)
        return self._page[1]

    async def _raster(self, file_id: str, page_index: int, crop: tuple[float, float, float, float]) -> dict[str, Any]:
        """`roofLines` đọc trên ảnh trang đã dựng (tải lại chỉ khi đổi trang): vắng → `missing`, hỏng → `error`."""
        if self._png[0] != (file_id, page_index):
            key = drawing_set_page(self._project_id, self._set_id, file_id, page_index)
            self._png = ((file_id, page_index), await _original(self._storage, key))
        png = self._png[1]
        if png is None:
            return {"status": "missing"}
        found = await _guarded(file_id, page_index, raster_roof_lines, png, crop)
        return {"status": "error"} if found is None else found

    async def doc(self, file_id: str, page_index: int, crop: tuple[float, float, float, float]) -> dict[str, Any]:
        """`machine.roofLines` của một hình: kết quả đọc (`ok`/`degenerate`) hay lý do không đọc. Nét vector của PDF
        trước; tệp ảnh và trang quét đọc trên ảnh trang."""
        if file_id not in self._pdf_keys:
            return await self._raster(file_id, page_index, crop)
        data = await self._data(file_id)
        if data is None:
            return {"status": "missing"}
        vectors = await self._vectors(data, file_id, page_index)
        found = None if vectors is None else await _guarded(file_id, page_index, view_roof_lines, vectors, crop)
        if found is not None and found["status"] == "scan":
            return await self._raster(file_id, page_index, crop)
        return {"status": "error"} if found is None else found


async def with_roof_lines(
    storage: ObjectStorage,
    guesses: Sequence[ViewGuess],
    pages: Sequence[tuple[str, int]],
    pdf_keys: Mapping[str, str],
    set_ref: tuple[str, str],
) -> list[ViewGuess]:
    """Thêm `machine.roofLines` (NHA-13) cho mọi hình máy xếp `roof` của bộ `set_ref` (`project_id`, `set_id`);
    `pdf_keys`: mã tệp PDF → khoá gốc, tệp khác đọc trên ảnh trang. Chỉ là tín
    hiệu nội bộ: chưa đo, chưa ai đọc (móc vào ráp mái: NO-672). Luôn có `status`; lỗi kho tạm thời khi đọc tệp gốc
    lan ra (hàng đợi thử lại cả lượt publish). Đọc tuần tự trong việc nền, không phải N+1 của request (R-20).
    """
    reader = _RoofReader(storage, pdf_keys, *set_ref)
    out = list(guesses)
    for index, guess in enumerate(guesses):
        if guess.kind == "roof":
            doc = await reader.doc(*pages[guess.page], guess.crop)
            out[index] = replace(guess, machine=guess.machine | {"roofLines": doc})
    return out


class _PendingRoof(NamedTuple):
    """Hình mái chờ đọc nét, chép ra khỏi DB trước khi chạm kho; `crop` ở dạng cột (`x_ratio`…)."""

    view_id: str
    file_id: str
    page_index: int
    crop: dict[str, float]


_FULL_CROP: Final = {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 1.0, "height_ratio": 1.0}


def has_roof_lines(machine: object) -> bool:
    """`machine` của hình đã có `roofLines` (đọc rồi, bất kể kết quả); vắng = chờ việc nền `drawing_set.roof_lines`."""
    return isinstance(machine, dict) and "roofLines" in machine


async def _pending_roofs(
    sessionmaker: async_sessionmaker[AsyncSession], set_id: str
) -> tuple[str, dict[str, str], list[_PendingRoof]]:
    """Dự án của bộ, khoá gốc các tệp PDF lành và hình mái chưa có `roofLines` của bộ chưa xoá, theo tệp rồi trang
    (mỗi tệp đọc một lần, `_RoofReader`). Session ngắn, trả kết nối trước khi chạm kho (K36); bộ không còn → không hình
    nào (dự án rỗng)."""
    async with sessionmaker() as db:
        views = (
            await db.execute(
                select(
                    DrawingSetViewRow.id,
                    DrawingSetViewRow.file_id,
                    DrawingSetViewRow.page_index,
                    DrawingSetViewRow.crop,
                    DrawingSetViewRow.machine,
                    DrawingSetRow.project_id,
                )
                .join(DrawingSetRow, DrawingSetRow.id == DrawingSetViewRow.set_id)
                .where(
                    DrawingSetViewRow.set_id == set_id,
                    DrawingSetViewRow.kind == "roof",
                    DrawingSetRow.deleted_at.is_(None),
                )
                .order_by(DrawingSetViewRow.file_id, DrawingSetViewRow.page_index)
            )
        ).all()
        files = (
            await db.execute(
                select(DrawingSetFileRow.id, DrawingSetFileRow.original_key).where(
                    DrawingSetFileRow.set_id == set_id,
                    DrawingSetFileRow.status == "complete",
                    DrawingSetFileRow.sniffed_kind == "pdf",
                    DrawingSetFileRow.original_key.is_not(None),
                )
            )
        ).all()
    pending = [
        _PendingRoof(view.id, view.file_id, view.page_index, view.crop or _FULL_CROP)
        for view in views
        if not has_roof_lines(view.machine)
    ]
    return (views[0].project_id if views else ""), {file_id: key for file_id, key in files}, pending


async def _store_roof_lines(
    sessionmaker: async_sessionmaker[AsyncSession], set_id: str, read: Sequence[tuple[_PendingRoof, dict[str, Any]]]
) -> int:
    """Dưới khoá dòng bộ (xếp hàng sau lượt N59 đang ghi): ghi `roofLines` cho hình **vẫn** là mái chưa có nét, cùng
    tệp, trang và khung như lúc đọc; hình đã bị xoá, đổi vùng hay đổi loại trong lúc đọc thì bỏ (lượt N59 đó đã xếp
    việc nền mới nếu còn mái chờ đọc). Phần còn lại của `machine` giữ nguyên. Trả số hình đã ghi."""
    async with session_scope(sessionmaker) as db:
        alive = (
            await db.execute(
                select(DrawingSetRow.id)
                .where(DrawingSetRow.id == set_id, DrawingSetRow.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if alive is None:
            return 0
        wanted = {pending.view_id: (pending, doc) for pending, doc in read}
        rows = (await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.id.in_(wanted)))).scalars()
        written = 0
        for row in rows:
            pending, doc = wanted[row.id]
            same = _PendingRoof(row.id, row.file_id, row.page_index, row.crop or _FULL_CROP) == pending
            if same and row.kind == "roof" and not has_roof_lines(row.machine):
                row.machine = (row.machine or {}) | {"roofLines": doc}
                written += 1
    return written


async def read_pending_roof_lines(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, set_id: str
) -> int:
    """Lõi của `drawing_set.roof_lines` (NO-751): đọc `roofLines` cho mọi hình mái chưa có của bộ rồi ghi; trả số hình
    đã ghi (giao lặp, bộ đã xoá hay không còn hình chờ → 0, J06).

    Chạy ở worker sau commit của N59, không trên đường request: tệp gốc (≤ `ORIGINAL_MAX_BYTES`) và PDFium không giữ
    kết nối DB hay khoá dòng nào. Cùng bộ đọc và kết quả với publish (`_RoofReader`); lỗi kho tạm thời lan ra để hàng
    đợi thử lại (J02). Hình chờ đọc chỉ thiếu `roofLines` trên dây, như hình đọc hỏng trước đây.
    """
    project_id, pdf_keys, pending = await _pending_roofs(sessionmaker, set_id)
    if not pending:
        return 0
    reader = _RoofReader(storage, pdf_keys, project_id, set_id)
    read: list[tuple[_PendingRoof, dict[str, Any]]] = []
    for view in pending:
        box = (view.crop["x_ratio"], view.crop["y_ratio"], view.crop["width_ratio"], view.crop["height_ratio"])
        read.append((view, await reader.doc(view.file_id, view.page_index, box)))
    return await _store_roof_lines(sessionmaker, set_id, read)


def _crop(guess: ViewGuess) -> dict[str, float]:
    """Khung theo tỉ lệ trang ở dạng cột `crop` (khoá như `CropRect` #5)."""
    x, y, width, height = (round(v, CROP_DIGITS) for v in guess.crop)
    return {"x_ratio": x, "y_ratio": y, "width_ratio": width, "height_ratio": height}


def view_rows(
    set_id: str, pages: Sequence[tuple[str, int]], guesses: Sequence[ViewGuess], clock: Clock
) -> list[DrawingSetViewRow]:
    """Dòng `drawing_set_views` nguồn `ai` cho từng đề xuất, `ord` theo thứ tự đề xuất (trang rồi khung)."""
    return [
        DrawingSetViewRow(
            id=new_id("dwv", clock),
            set_id=set_id,
            file_id=pages[guess.page][0],
            ord=ord_,
            page_index=pages[guess.page][1],
            crop=_crop(guess),
            source="ai",
            kind=guess.kind,
            kind_confidence=guess.kind_confidence,
            title_text=guess.title_text,
            storey_label=guess.storey_label,
            storey_no=guess.storey_no,
            storey_confidence=guess.storey_confidence,
            machine=guess.machine,
        )
        for ord_, guess in enumerate(guesses)
    ]


async def publish_views(
    sessionmaker: async_sessionmaker[AsyncSession],
    set_id: str,
    rows: Sequence[DrawingSetViewRow],
    units: UnitCounts,
) -> bool:
    """Dưới khoá dòng bộ: còn `analyzing` (chưa xoá) thì thay mọi hình bằng `rows`, lưu bằng chứng hệ đơn vị `units`
    của cả bộ (`units_metric`, `units_imperial`; NO-702), bộ sang `review` 100 %.

    Xoá hình cũ trước khi chèn: lượt giao lặp tới sau một lượt dở không nhân đôi hình (J06). Trả đã ghi.
    """
    async with session_scope(sessionmaker) as db:
        drawing_set = (
            await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id).with_for_update())
        ).scalar_one_or_none()
        if drawing_set is None or drawing_set.status != "analyzing" or drawing_set.deleted_at is not None:
            return False
        await db.execute(delete(DrawingSetViewRow).where(DrawingSetViewRow.set_id == set_id))
        db.add_all(rows)
        drawing_set.status, drawing_set.progress_percent = "review", 100
        drawing_set.units_metric, drawing_set.units_imperial = units
    return True


async def publish_set(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    project_id: str,
    set_id: str,
    pages: Sequence[tuple[str, int]],
    clock: Clock,
    pdf_keys: Mapping[str, str],
) -> bool:
    """Đọc kết quả mọi trang, đề xuất hình (kèm nét mái của hình mái trên tệp PDF `pdf_keys`) và ghi cùng hệ đơn vị
    của bộ; trả `True` khi bộ đã sang `review`."""
    readings = await page_readings(storage, project_id, set_id, pages)
    guesses, _, units = await asyncio.to_thread(solve_set, readings)  # luật chữ thuần Python, vài giây/40 trang (R-23)
    guesses = await with_roof_lines(storage, guesses, pages, pdf_keys, (project_id, set_id))
    return await publish_views(sessionmaker, set_id, view_rows(set_id, pages, guesses, clock), units)
