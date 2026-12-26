"""Đọc vẻ ngoài ngôi nhà của bộ hồ sơ lúc phân tích và lưu vào `drawing_sets.appearance` (MAU-01).

Chạy trong `drawing_set.publish`, trước khi bộ sang màn duyệt: lỗi kho tạm thời làm cả task thử lại (ghi đè, an toàn),
còn trang vắng hay ảnh hỏng chỉ mất màu, không chặn bộ. Luật đọc ở `packages.domain.drawing_set.appearance` (chữ) và
`packages.vision.appearance` (ảnh); N5 trả kết quả ra ở `documentLook`.

shortcut: ảnh phối cảnh chỉ tìm ở trang đầu mỗi tệp (tờ bìa PDF, hay tệp ảnh rời), tối đa `PHOTO_FILES_MAX` tệp; bộ để
phối cảnh giữa tập PDF thì chỉ có màu theo chữ — cần thì quét mọi trang, giá ~0,3 s mỗi trang.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Any, Final

import cv2
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets.analysis import ORIGINAL_MAX_BYTES, page_readings
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow
from packages.domain.drawing_set.appearance import house_look
from packages.storage.keys import drawing_set_page
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.appearance import page_colours
from packages.vision.preprocess import VisionError

__all__ = ["PHOTO_FILES_MAX", "first_photo", "read_look", "save_look"]

_log: Final = logging.getLogger(__name__)

PHOTO_FILES_MAX: Final = 12
"""Số tệp tối đa được giải mã trang đầu để tìm ảnh phối cảnh (mỗi trang tới 24 Mpx)."""


class _NoPageError(Exception):
    """Ảnh trang vắng hay quá trần: bỏ trang đó."""


def _no_page() -> Exception:
    """Ngoại lệ của `read_all_capped` khi ảnh trang vắng hay vượt trần."""
    return _NoPageError()


async def first_photo[T](
    storage: ObjectStorage,
    project_id: str,
    set_id: str,
    pages: Sequence[tuple[str, int]],
    read: Callable[[bytes], T | None],
) -> T | None:
    """`read` của ảnh phối cảnh đầu tiên đọc được trong `pages` (`page_colours`, `photo_jpeg`); tuần tự trong việc nền,
    không phải N+1 của request."""
    for file_id, index in pages:
        key = drawing_set_page(project_id, set_id, file_id, index)
        try:
            png = await read_all_capped(
                storage, key, max_bytes=ORIGINAL_MAX_BYTES, too_large=_no_page, on_missing=_no_page
            )
            found = await asyncio.to_thread(read, png)
        except (_NoPageError, VisionError, cv2.error) as exc:
            _log.warning("drawing_set_photo_unreadable", extra={"key": key, "error": repr(exc)})
            continue
        if found is not None:
            return found
    return None


async def read_look(
    storage: ObjectStorage, project_id: str, set_id: str, pages: Sequence[tuple[str, int]]
) -> dict[str, Any] | None:
    """Vẻ ngoài của bộ từ chữ mọi trang và ảnh trang đầu mỗi tệp; không đọc được gì → `None`."""
    readings = await page_readings(storage, project_id, set_id, pages)
    covers = [page for page in pages if page[1] == 0][:PHOTO_FILES_MAX]
    photo = await first_photo(storage, project_id, set_id, covers, page_colours)
    texts = [text.text for reading in readings for text in reading.texts]
    colours = None if photo is None else asdict(photo)
    return await asyncio.to_thread(house_look, texts, colours)


async def save_look(sessionmaker: async_sessionmaker[AsyncSession], set_id: str, look: dict[str, Any] | None) -> None:
    """Ghi vẻ ngoài vào bộ còn `analyzing`; bộ đã sang trạng thái khác thì lượt này đến muộn, không ghi (J06)."""
    async with session_scope(sessionmaker) as db:
        await db.execute(
            update(DrawingSetRow)
            .where(DrawingSetRow.id == set_id, DrawingSetRow.status == "analyzing")
            .values(appearance=look)
        )
