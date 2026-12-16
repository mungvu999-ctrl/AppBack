"""NHA-14 nối hai chặng thật: `drawing_set.analyze` ghi lớp chữ PDF, `ml.infer.drawing_set.read` dùng nó thay OCR.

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
from packages.ml_contracts.artifacts import TextPx
from packages.ml_contracts.drawing_sets import DrawingSetReadPayload, reading_from_json
from packages.storage.keys import drawing_set_original, drawing_set_reading
from packages.storage.local import LocalDiskStorage
from packages.testing.fixtures.clock import FakeClock
from packages.vision.preprocess.tests.synthetic import make_pdf


class RaisingReader:
    """Bộ đọc chữ không được phép gọi: trang có lớp chữ PDF phải bỏ qua OCR."""

    def read(self, image: np.ndarray) -> tuple[TextPx, ...]:
        """Luôn ném — `AssertionError` không bị `_texts` nuốt nên test hỏng ngay nếu OCR chạy."""
        raise AssertionError("OCR không được gọi khi trang có lớp chữ PDF")


async def test_vector_pdf_page_is_read_from_text_layer_without_ocr(
    db_sessionmaker: Maker, local_storage: LocalDiskStorage, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PDF vector qua `analyze_set` rồi `read_pages` với bộ đọc luôn ném: mỗi trang `read=True`, chữ đúng như PDF."""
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
    assert await read_pages(local_storage, payload.model_copy(update={"pages": pages}), RaisingReader()) == 2
    for page in pages:
        key = drawing_set_reading(project_id, set_id, pdf, page.page_index)
        doc = reading_from_json(b"".join([chunk async for chunk in local_storage.open_read(key)]))
        assert (doc.read, [t.text for t in doc.texts]) == (True, ["i=2%"])
