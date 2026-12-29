"""Model trên dây của AI chọn phong cách (HOP-DONG-AID-01, camelCase; trường tuỳ chọn **vắng**, không `null`, W2)."""

from typing import Annotated, Any, Final, Literal

from pydantic import BeforeValidator, StringConstraints

from apps.api.core.wire import WireDatetime, WireModel, WireRequest
from packages.core.text import clean_text

type DesignStyleId = Literal[
    "japandi",
    "scandinavian",
    "modern-min",
    "modern-lux",
    "indochine",
    "wabi-sabi",
    "industrial",
    "tropical",
    "korean-min",
    "neoclassic",
    "midcentury",
    "rustic",
]
type DesignConceptStatus = Literal["queued", "running", "done", "failed"]


class DesignConcept(WireModel):
    """Một concept: `styleId` vắng khi lượt AI-tự-chọn chưa chọn xong; `result` chỉ khi `done`.

    `result.look` (tuỳ chọn, vắng ở concept cũ) là màu mặt ngoài, đúng tên trường của `documentLook` (N5).
    """

    id: str
    style_id: DesignStyleId | None = None
    suggested: bool
    status: DesignConceptStatus
    failure_code: str | None = None
    created_at: WireDatetime
    started_at: WireDatetime | None = None
    ended_at: WireDatetime | None = None
    result: dict[str, Any] | None = None


class DesignConceptState(WireModel):
    """N47: công tắc, kiểu AI đề xuất mới nhất, concept đang chọn; `photoEnabled` = tạo ảnh đẹp dùng được."""

    enabled: bool
    photo_enabled: bool
    suggested_style_id: DesignStyleId | None = None
    active: DesignConcept | None = None


class SelectDesignConceptIn(WireRequest):
    """Thân N48: `styleId` vắng hoặc `null` = quay về đề xuất AI."""

    style_id: DesignStyleId | None = None


IMAGE_MAX_BYTES: Final = 6_000_000
_IMAGE_MAX_CHARS: Final = IMAGE_MAX_BYTES // 3 * 4
PROMPT_MAX: Final = 1000


def _clean_prompt(value: Any) -> Any:
    """Trim + NFC; ký tự điều khiển (trừ xuống dòng và tab) hay đảo chiều → `ValueError` (422 `prompt`)."""
    return clean_text(value, allow_controls="\n\t") if isinstance(value, str) else value


class RenderPhotoIn(WireRequest):
    """Thân `scene-photo`: `image` là base64 (không tiền tố `data:`) của PNG/JPEG ≤ 6 MB, `prompt` là câu mô tả."""

    image: Annotated[str, StringConstraints(min_length=1, max_length=_IMAGE_MAX_CHARS)]
    prompt: Annotated[str, BeforeValidator(_clean_prompt), StringConstraints(min_length=1, max_length=PROMPT_MAX)]
