"""Hai chặng thật nối nhau: PDF có lớp chữ vẫn đọc bằng OCR trên ảnh trang, chữ của PDF không vào kết quả.

Đặt ở `tests/` vì phải nhập cả `apps.api` lẫn `apps.ml` (`.importlinter` cấm hai app nhập nhau, kể cả test của
chúng). DB, kho đĩa, PDFium, tách khung đều thật; chỉ `send_task` bị bắt lại tại chỗ.
"""

from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel

from apps.api.drawing_sets import jobs
from apps.api.drawing_sets.jobs import analyze_set
from apps.api.drawing_sets.tests.test_set_jobs import Maker, _analyzing_set
from apps.ml.drawing_set_read.tasks import read_pages
from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.ml_contracts.drawing_sets import DrawingSetReadPayload, reading_from_json
from packages.storage.keys import drawing_set_original, drawing_set_reading
from packages.storage.local import LocalDiskStorage
from packages.testing.fixtures.clock import FakeClock
from packages.vision.preprocess.tests.synthetic import make_pdf


class FixedReader:
    """Bộ đọc chữ trả một mục cố định và đếm lượt gọi."""

    def __init__(self) -> None:
        """Chưa có lượt gọi nào."""
        self.calls = 0

    def read(self, image: np.ndarray) -> tuple[TextPx, ...]:
        """Một mục "BẾP" ở góc ảnh, khác chữ ghi trong PDF."""
        self.calls += 1
        return (TextPx(text="BẾP", box=BoxPx(x_min=1, y_min=1, x_max=20, y_max=9), confidence=0.9),)


async def test_pdf_with_a_text_layer_is_still_read_by_ocr(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PDF ghi chữ "i=2%" qua `analyze_set` rồi `read_pages`: OCR chạy trên mọi trang, kết quả chỉ có chữ OCR trả."""
    sent: list[Any] = []

    def record(name: str, body: BaseModel, *, countdown: float | None = None) -> None:
        """Ghi payload đã gửi thay vì đẩy lên broker."""
        sent.append(body)

    monkeypatch.setenv("DB_AFTER_COMMIT_INLINE", "1")
    monkeypatch.setattr(jobs, "send_task", record)
    project_id, set_id, (pdf, _) = await _analyzing_set(db_sessionmaker, local_storage)
    vector = make_pdf(2, ops=b"BT /F2 40 Tf 100 700 Td (i=2%) Tj ET\n")
    original = drawing_set_original(project_id, set_id, pdf, "pdf")
    await local_storage.put(original, vector, content_type="application/pdf", max_bytes=len(vector))
    assert await analyze_set(db_sessionmaker, local_storage, set_id, fake_clock) is True
    (payload,) = [body for body in sent if isinstance(body, DrawingSetReadPayload)]
    pages = tuple(page for page in payload.pages if page.file_id == pdf)
    reader = FixedReader()
    assert await read_pages(local_storage, payload.model_copy(update={"pages": pages}), reader) == 2
    assert reader.calls >= 2
    for page in pages:
        key = drawing_set_reading(project_id, set_id, pdf, page.page_index)
        doc = reading_from_json(b"".join([chunk async for chunk in local_storage.open_read(key)]))
        assert (doc.read, {t.text for t in doc.texts}) == (True, {"BẾP"})
