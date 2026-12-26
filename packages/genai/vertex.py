"""Gọi Gemini `generateContent`: `ApiKeyGemini` (khoá Gemini API thường) và `VertexGemini` (service account, AID-01).

Hai lớp chỉ khác địa chỉ và cách xác thực; phần chung ở `_Gemini`: dựng thân, thử lại 429/500/503/504 lùi dần trong một
trần thời gian, che bí mật trong câu lỗi, đọc đáp án JSON hoặc ảnh. Lớp HTTP (`Post`) và `sleep` tiêm được để test
không cần mạng.
"""

import base64
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from typing import Any, ClassVar, Final, Protocol

from packages.genai.port import (
    GENAI_AUTH,
    GENAI_BAD_RESPONSE,
    GENAI_REFUSED,
    GENAI_UNAVAILABLE,
    GenAI,
    GenAIError,
    GenAIResult,
    ImagePart,
    Part,
    TextPart,
    Thinking,
)
from packages.genai.settings import GenAISettings

SCOPE: Final = "https://www.googleapis.com/auth/cloud-platform"
ENDPOINT: Final = (
    "https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{model}"
    ":generateContent"
)
API_KEY_ENDPOINT: Final = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_S: Final = 60.0
MAX_ATTEMPTS: Final = 3
BUDGET_S: Final = 150.0
"""Trần thời gian một lời gọi JSON, gồm mọi lần thử lại: năm lời gọi một lượt ≤ 12,5 phút, dưới trần quét `running`
15 phút (`design_director_running_max_age_s`)."""
IMAGE_BUDGET_S: Final = 120.0
"""Trần một lời gọi tạo ảnh, một lần đợi được dùng hết: người dùng đang chờ request này, nginx cắt sau 130 s."""
MAX_OUTPUT_TOKENS: Final = 8192
RETRY_STATUSES: Final = frozenset({429, 500, 503, 504})
_ERROR_BODY_CHARS: Final = 300

type Post = Callable[[str, Mapping[str, str], bytes, float], tuple[int, bytes]]


class Credentials(Protocol):
    """Phần của `google.oauth2.service_account.Credentials` mà lớp này dùng."""

    @property
    def valid(self) -> bool:
        """Token còn hạn."""
        ...

    @property
    def token(self) -> str | None:
        """Bearer token hiện tại."""
        ...

    def refresh(self, request: Any) -> None:
        """Lấy token mới qua transport `request` của google-auth."""
        ...


def urllib_post(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    """POST bằng `urllib.request`; mã HTTP lỗi trả về như kết quả, lỗi mạng ném `OSError`."""
    req = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")  # noqa: S310 — URL https cố định
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — URL https cố định
            return int(resp.status), bytes(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _google_request() -> Any:
    """Transport làm mới token của google-auth trên urllib3 (đã có trong lock)."""
    import urllib3
    from google.auth.transport.urllib3 import Request

    return Request(urllib3.PoolManager(timeout=urllib3.Timeout(total=30.0)))  # type: ignore[no-untyped-call]


def _part_json(part: Part) -> dict[str, Any]:
    """Một phần nội dung theo dạng dây của Gemini (`text` hoặc `inlineData` base64)."""
    if isinstance(part, TextPart):
        return {"text": part.text}
    return {"inlineData": {"mimeType": part.mime, "data": base64.b64encode(part.data).decode("ascii")}}


def request_body(parts: Sequence[Part], schema: Mapping[str, Any], thinking: Thinking) -> dict[str, Any]:
    """Thân `generateContent`: một lượt `user`, đầu ra JSON ép theo `schema`."""
    return {
        "contents": [{"role": "user", "parts": [_part_json(p) for p in parts]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": dict(schema),
            "thinkingConfig": {"thinkingLevel": thinking.upper()},  # enum của `generateContent` viết hoa
            "maxOutputTokens": MAX_OUTPUT_TOKENS,
        },
    }


def image_request_body(parts: Sequence[Part]) -> dict[str, Any]:
    """Thân `generateContent` xin ảnh cỡ 2K; tỉ lệ khung để mô hình theo ảnh gửi kèm. Mô hình tạo ảnh không nhận
    `maxOutputTokens` (https://ai.google.dev/gemini-api/docs/image-generation)."""
    return {
        "contents": [{"role": "user", "parts": [_part_json(p) for p in parts]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"imageSize": "2K"}},
    }


def parse_image(raw: bytes) -> ImagePart:
    """Ảnh đầu tiên của `candidates[0]` không phải phần `thought`. Đáp án không có ảnh → `GENAI_REFUSED` kèm lý do của
    Google; sai dạng → `GENAI_BAD_RESPONSE`."""
    try:
        parts = json.loads(raw)["candidates"][0]["content"]["parts"]
        blob = next(p["inlineData"] for p in parts if "inlineData" in p and not p.get("thought"))
        return ImagePart(base64.b64decode(blob["data"], validate=True), blob["mimeType"])
    except (LookupError, StopIteration):
        reasons = re.findall(r'"(?:blockReason|finishReason)"\s*:\s*"(\w+)"', raw.decode(errors="replace"))
        raise GenAIError(GENAI_REFUSED, f"không có ảnh: {', '.join(reasons) or 'không nêu lý do'}") from None
    except (ValueError, TypeError, AttributeError):
        raise GenAIError(GENAI_BAD_RESPONSE, "đáp án ảnh sai dạng") from None


def parse_response(raw: bytes) -> tuple[dict[str, Any], int, int]:
    """Lấy JSON từ `candidates[0]` (bỏ phần `thought`) + token vào/ra; sai dạng → `GENAI_BAD_RESPONSE`."""
    try:
        res = json.loads(raw)
        parts = res["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise GenAIError(GENAI_BAD_RESPONSE, "không có candidate hoặc bị chặn") from None
    try:
        data = json.loads(text)
    except ValueError:
        raise GenAIError(GENAI_BAD_RESPONSE, "đầu ra không phải JSON") from None
    if not isinstance(data, dict):
        raise GenAIError(GENAI_BAD_RESPONSE, "đầu ra không phải đối tượng JSON")
    usage = res.get("usageMetadata") or {}
    return data, int(usage.get("promptTokenCount", 0)), int(usage.get("candidatesTokenCount", 0))


class _Gemini(ABC):
    """Phần chung của hai bản `GenAI` thật; lớp con cho địa chỉ, tên header xác thực và bí mật."""

    auth_header: ClassVar[str]
    auth_format: ClassVar[str]

    def __init__(self, url: str, post: Post, sleep: Callable[[float], None]) -> None:
        """Giữ địa chỉ `generateContent` (không bao giờ chứa khoá) và hai hàm tiêm được."""
        self._url = url
        self._post = post
        self._sleep = sleep

    @abstractmethod
    def _secret(self) -> str:
        """Khoá hay token gửi trong header của lần thử này."""

    def generate_json(
        self, parts: Sequence[Part], schema: Mapping[str, Any], *, thinking: Thinking = "low"
    ) -> GenAIResult:
        """Xem `GenAI.generate_json`."""
        started = time.monotonic()
        data, tokens_in, tokens_out = parse_response(
            self._call(request_body(parts, schema, thinking), TIMEOUT_S, BUDGET_S)
        )
        return GenAIResult(data, tokens_in, tokens_out, round(time.monotonic() - started, 3))

    def generate_image(self, parts: Sequence[Part]) -> ImagePart:
        """Xem `GenAI.generate_image`."""
        return parse_image(self._call(image_request_body(parts), IMAGE_BUDGET_S, IMAGE_BUDGET_S))

    def _call(self, payload: Mapping[str, Any], timeout_s: float, budget_s: float) -> bytes:
        """Thân đáp án 200; thử lại lỗi tạm thời trong `budget_s`. Khoá bị từ chối → `GENAI_AUTH`, hết lượt →
        `GENAI_UNAVAILABLE`, mã khác → `GENAI_BAD_RESPONSE`; câu lỗi đã che bí mật."""
        deadline = time.monotonic() + budget_s
        body = json.dumps(payload).encode()
        last = ""
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                self._sleep(2.0 * 2 ** (attempt - 1))
            secret = self._secret()
            left = deadline - time.monotonic()
            if left <= 0:
                break
            headers = {"Content-Type": "application/json", self.auth_header: self.auth_format.format(secret)}
            try:
                status, raw = self._post(self._url, headers, body, min(timeout_s, left))
            except (OSError, http.client.HTTPException) as exc:  # URLError, TimeoutError, đứt giữa thân
                last = f"lỗi mạng: {type(exc).__name__}"
                continue
            if status == 200:
                return raw
            detail = f"HTTP {status}: {raw.decode(errors='replace').replace(secret, '***')[:_ERROR_BODY_CHARS]}"
            # Gemini API trả 400 `INVALID_ARGUMENT` cho khoá sai, không phải 401.
            if status in (401, 403) or (status == 400 and b"API_KEY_INVALID" in raw):
                raise GenAIError(GENAI_AUTH, detail)
            if status not in RETRY_STATUSES:
                raise GenAIError(GENAI_BAD_RESPONSE, detail)
            last = detail
        raise GenAIError(GENAI_UNAVAILABLE, f"hết lượt thử hoặc hết giờ; {last}")


class ApiKeyGemini(_Gemini):
    """Gemini API bằng khoá thường; `repr` mặc định của lớp không in trường nào nên không lộ khoá."""

    auth_header = "x-goog-api-key"
    auth_format = "{}"

    def __init__(
        self, key: str, *, model: str, post: Post = urllib_post, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        """Nhận khoá đã kiểm (`GenAISettings.api_key`) và tên mô hình."""
        super().__init__(API_KEY_ENDPOINT.format(model=model), post, sleep)
        self._key = key

    def _secret(self) -> str:
        """Chính khoá, không hết hạn."""
        return self._key


class VertexGemini(_Gemini):
    """Gemini trên Vertex AI; dùng chung được giữa các luồng (làm mới token có khoá)."""

    auth_header = "Authorization"
    auth_format = "Bearer {}"

    def __init__(
        self,
        credentials: Credentials,
        *,
        project: str,
        model: str,
        post: Post = urllib_post,
        sleep: Callable[[float], None] = time.sleep,
        google_request: Callable[[], Any] = _google_request,
    ) -> None:
        """Nhận credentials (đã gắn scope), dự án, mô hình; `post`/`sleep`/`google_request` tiêm cho test."""
        super().__init__(ENDPOINT.format(project=project, model=model), post, sleep)
        self._credentials = credentials
        self._google_request = google_request
        self._lock = threading.Lock()

    def _secret(self) -> str:
        """Bearer token còn hạn; làm mới dưới khoá khi hết hạn. Lỗi làm mới → `GENAI_AUTH`/`GENAI_UNAVAILABLE`."""
        from google.auth import exceptions

        with self._lock:
            if not self._credentials.valid:
                try:
                    self._credentials.refresh(self._google_request())
                except exceptions.RefreshError:
                    raise GenAIError(GENAI_AUTH, "làm mới token thất bại") from None
                except exceptions.TransportError:
                    raise GenAIError(GENAI_UNAVAILABLE, "không tới được máy chủ token") from None
            token = self._credentials.token
        if not token:
            raise GenAIError(GENAI_AUTH, "không có token")
        return token


def create_genai(settings: GenAISettings, *, model: str | None = None) -> GenAI | None:
    """Cổng thật từ cấu hình: có khoá thường thì Gemini API, không thì Vertex; `None` khi chưa có khoá (tính năng tắt).

    `model` vắng = `design_director_model`.
    """
    model = model or settings.design_director_model
    if key := settings.api_key():
        return ApiKeyGemini(key, model=model)
    info = settings.service_account_info()
    project = settings.project()
    if info is None or project is None:
        return None
    from google.oauth2 import service_account

    try:
        creds = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
            info, scopes=[SCOPE]
        )
    except (ValueError, KeyError):
        raise GenAIError(GENAI_AUTH, "khoá service account không hợp lệ") from None
    return VertexGemini(creds, project=project, model=model)
