"""Tạo ảnh đẹp từ ảnh chụp cảnh 3D (GEMINI-01): kiểm ảnh vào, đếm hạn mức, gọi mô hình tạo ảnh, trả thẳng byte ảnh.

Không lưu gì. Không giữ kết nối DB trong lúc kiểm ảnh và chờ AI (tới 120 s): giao dịch của request được commit ngay sau
câu đọc duy nhất, kết nối về pool. Ảnh sai bị từ chối **trước** khi đếm hạn mức; lượt AI hỏng vẫn tính vào hạn mức như
N48, vì Google đã nhận yêu cầu.
"""

import asyncio
import base64
import binascii
import io
import logging
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Final

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import Response

from apps.api.core.ratelimit import over_quota
from apps.api.design_director.errors import (
    DESIGN_DIRECTOR_DISABLED,
    DESIGN_DIRECTOR_PHOTO_FAILED,
    DESIGN_DIRECTOR_PHOTO_REFUSED,
    DESIGN_DIRECTOR_QUOTA,
    RETRY_AFTER_S,
)
from apps.api.design_director.schemas import RenderPhotoIn
from packages.core.error_codes import FILE_CORRUPT, FILE_TYPE_MISMATCH, IMAGE_TOO_LARGE, VALIDATION
from packages.db.models.projects import Project
from packages.domain.design_director.prompts import photo_prompt
from packages.genai import GENAI_REFUSED, GenAI, GenAIError, ImagePart, Part, TextPart
from packages.storage.sniff import IMAGE_KINDS, SNIFF_BYTES, sniff

_log: Final = logging.getLogger(__name__)

PHOTO_BODY_LIMIT: Final = 8 * 1024 * 1024
"""Trần thân = `client_max_body_size` của nginx cho `/api/`: vừa 6 MB ảnh dạng base64 (8.000.000 ký tự) và câu mô tả."""
MAX_SIDE: Final = 4096
_DAY_S: Final = 24 * 3600
_CALLS: Final = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scene-photo")
"""Luồng riêng cho lời gọi AI: mỗi lượt chặn tới 120 s, để chung thì hết luồng của `asyncio.to_thread` mà mọi route
khác dùng. shortcut: lượt thứ năm cùng lúc trong một tiến trình phải xếp hàng; đông người dùng thì chuyển
thành việc nền."""


def _check_image(content_b64: str) -> ImagePart:
    """Base64 → ảnh PNG/JPEG giải mã được, cạnh dài ≤ `MAX_SIDE`; sai → 422.

    Loại lấy từ magic bytes; kích thước đọc ở đầu tệp và so **trước** `load()`, nên ảnh nén bom không được giải nén.
    """
    try:
        data = base64.b64decode(content_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise VALIDATION.error(field="image") from exc
    kind = sniff(data[:SNIFF_BYTES])
    if kind not in IMAGE_KINDS:
        raise FILE_TYPE_MISMATCH.error()
    try:
        with Image.open(io.BytesIO(data), formats=[kind.upper()]) as image:
            if max(image.size) > MAX_SIDE:
                raise IMAGE_TOO_LARGE.error()
            image.load()
    except Image.DecompressionBombError as exc:
        raise IMAGE_TOO_LARGE.error() from exc
    except (OSError, SyntaxError, ValueError, struct.error) as exc:
        raise FILE_CORRUPT.error() from exc
    return ImagePart(data, f"image/{kind}")


async def render_photo(
    request: Request,
    db: AsyncSession,
    *,
    project_id: str,
    body: RenderPhotoIn,
    now: datetime,
    quota: int,
    genai: GenAI | None,
) -> Response:
    """Một lượt tạo ảnh; `genai` `None` = tính năng tắt. Hạn mức đếm theo chủ dự án mỗi ngày UTC, như N48."""
    if genai is None:
        raise DESIGN_DIRECTOR_DISABLED.error(retry_after=RETRY_AFTER_S)
    owner = (await db.execute(select(Project.created_by).where(Project.id == project_id))).scalar_one()
    await db.commit()
    image = await asyncio.to_thread(_check_image, body.image)
    bucket = f"{owner}:{now.astimezone(UTC).date().isoformat()}"
    wait = await over_quota(
        request, "design_director_photo", bucket, quota=quota, window_s=_DAY_S, store="safe", on_error="closed"
    )
    if wait is not None:
        raise DESIGN_DIRECTOR_QUOTA.error(retry_after=wait)
    parts: list[Part] = [TextPart(photo_prompt(body.prompt)), image]
    try:
        photo = await asyncio.get_running_loop().run_in_executor(_CALLS, genai.generate_image, parts)
    except GenAIError as exc:
        _log.warning("design_director_photo_failed", extra={"project_id": project_id, "error": str(exc)})
        code = DESIGN_DIRECTOR_PHOTO_REFUSED if exc.code == GENAI_REFUSED else DESIGN_DIRECTOR_PHOTO_FAILED
        raise code.error(retry_after=RETRY_AFTER_S) from None
    kind = sniff(photo.data[:SNIFF_BYTES])
    if kind not in IMAGE_KINDS:
        _log.warning("design_director_photo_not_image", extra={"project_id": project_id, "mime": photo.mime})
        raise DESIGN_DIRECTOR_PHOTO_FAILED.error(retry_after=RETRY_AFTER_S)
    return Response(photo.data, media_type=f"image/{kind}", headers={"Cache-Control": "no-store"})
