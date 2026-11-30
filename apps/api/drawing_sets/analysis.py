"""Chặng cuối của lượt phân tích bộ hồ sơ (`drawing_set.publish`, K-32a PR(3)): kết quả đọc → hình `ai`.

Đọc `PageReadingDoc` worker `ml` ghi cho từng trang (có trần byte, kiểm hợp đồng — worker `ml` không được tin),
gọi `packages.domain.drawing_set.set_analysis.guess_views` (loại K-14, tên, tầng của cả bộ, khung tên K-65), thêm
nét mái đọc từ PDF vector cho hình mái (NHA-13, `machine.roofLines`), rồi dưới khoá dòng bộ thay mọi hình bằng hình
máy đề xuất và chuyển bộ sang `review`. Trang thiếu/hỏng kết quả → một hình cả trang `other` + `NO_TEXT` (như bản
tạm PR(2)): lỗi một trang không làm hỏng cả bộ.

Worker nhập module này qua `jobs.py`, nên chỉ nhập `packages.*` (không `fastapi`, không `apps.api.core`).
"""

import asyncio
import ctypes
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Final

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 5.14 không có py.typed
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packages.core.clock import Clock
from packages.core.errors import AppError
from packages.core.ids import new_id
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.domain.drawing_set.set_analysis import PageReading, Text, ViewGuess, guess_views
from packages.ml_contracts.artifacts import ARTIFACT_JSON_MAX_BYTES
from packages.ml_contracts.drawing_sets import PageReadingDoc, reading_from_json
from packages.storage.keys import drawing_set_reading
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.preprocess import VisionError
from packages.vision.preprocess.pdf_vector import PdfPageVectors, pdf_page_vectors
from packages.vision.roofs.lines import view_roof_lines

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
    """Tệp gốc PDF để đọc nét mái; vắng hay quá trần → `None` (ghi log, `status: missing`). Lỗi kho tạm thời lan ra."""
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
    """Đọc `roofLines` từng hình mái; giữ **một** tệp gốc (≤ `ORIGINAL_MAX_BYTES`) và **một** trang vector trong bộ
    nhớ mỗi lúc. Đề xuất theo thứ tự trang, trang theo thứ tự tệp, nên mỗi tệp đọc một lần, mỗi trang mở PDFium một
    lần dù có nhiều hình mái; lỗi cũng được nhớ (không mở lại trang hỏng)."""

    def __init__(self, storage: ObjectStorage, pdf_keys: Mapping[str, str]) -> None:
        """Bộ đọc rỗng cho các tệp PDF `pdf_keys` (mã tệp → khoá gốc)."""
        self._storage, self._pdf_keys = storage, pdf_keys
        self._file: tuple[str, bytes | None] = ("", None)
        self._page: tuple[tuple[str, int], PdfPageVectors | None] = (("", -1), None)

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

    async def doc(self, file_id: str, page_index: int, crop: tuple[float, float, float, float]) -> dict[str, Any]:
        """`machine.roofLines` của một hình: kết quả đọc (`ok`/`scan`/`degenerate`) hay lý do không đọc."""
        if file_id not in self._pdf_keys:
            return {"status": "notPdf"}
        data = await self._data(file_id)
        if data is None:
            return {"status": "missing"}
        vectors = await self._vectors(data, file_id, page_index)
        found = None if vectors is None else await _guarded(file_id, page_index, view_roof_lines, vectors, crop)
        return {"status": "error"} if found is None else found


async def with_roof_lines(
    storage: ObjectStorage, guesses: Sequence[ViewGuess], pages: Sequence[tuple[str, int]], pdf_keys: Mapping[str, str]
) -> list[ViewGuess]:
    """Thêm `machine.roofLines` (NHA-13) cho mọi hình máy xếp `roof`; `pdf_keys`: mã tệp PDF → khoá gốc. Chỉ là tín
    hiệu nội bộ: chưa đo, chưa ai đọc (móc vào ráp mái: NO-672). Luôn có `status`; lỗi kho tạm thời khi đọc tệp gốc
    lan ra (hàng đợi thử lại cả lượt publish). Đọc tuần tự trong việc nền, không phải N+1 của request (R-20).
    """
    reader = _RoofReader(storage, pdf_keys)
    out = list(guesses)
    for index, guess in enumerate(guesses):
        if guess.kind == "roof":
            doc = await reader.doc(*pages[guess.page], guess.crop)
            out[index] = replace(guess, machine=guess.machine | {"roofLines": doc})
    return out


type CropBox = tuple[float, float, float, float]


async def review_roof_lines(
    storage: ObjectStorage, pdf_keys: Mapping[str, str], views: Sequence[tuple[str, int, CropBox]]
) -> list[dict[str, Any] | None]:
    """`machine.roofLines` cho hình người duyệt vừa xếp `roof` ở N59 (NO-675), cùng thứ tự `(tệp, trang, khung)`.

    Cùng bộ đọc và trần với publish (`_RoofReader`, ≤ `ORIGINAL_MAX_BYTES`, PDFium ở luồng phụ). Khác publish: lỗi kho
    (`AppError`, kể cả 503) không lan ra mà thành `None` (ghi log) — lượt lưu bản duyệt không được hỏng vì nét mái;
    hình đó chưa có `roofLines` nên lượt lưu sau đọc lại. Người gọi xếp `views` theo tệp/trang để mỗi tệp đọc một lần.
    """
    reader = _RoofReader(storage, pdf_keys)
    out: list[dict[str, Any] | None] = []
    for file_id, page_index, crop in views:
        try:
            out.append(await reader.doc(file_id, page_index, crop))
        except AppError as exc:
            _log.warning("drawing_set_review_roof_lines_skipped", extra={"file_id": file_id, "error": exc.code.code})
            out.append(None)
    return out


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
    sessionmaker: async_sessionmaker[AsyncSession], set_id: str, rows: Sequence[DrawingSetViewRow]
) -> bool:
    """Dưới khoá dòng bộ: còn `analyzing` (chưa xoá) thì thay mọi hình bằng `rows`, bộ sang `review` 100 %.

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
    """Đọc kết quả mọi trang, đề xuất hình (kèm nét mái của hình mái trên tệp PDF `pdf_keys`) và ghi; trả `True`
    khi bộ đã sang `review`."""
    readings = await page_readings(storage, project_id, set_id, pages)
    guesses = await asyncio.to_thread(guess_views, readings)  # luật chữ thuần Python, vài giây cho 40 trang (R-23)
    guesses = await with_roof_lines(storage, guesses, pages, pdf_keys)
    return await publish_views(sessionmaker, set_id, view_rows(set_id, pages, guesses, clock))
