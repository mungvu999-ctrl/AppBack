"""`ApiKeyGemini`, `VertexGemini`, `GenAISettings`, `create_genai`, `FakeGenAI`: không mạng."""

import base64
import http.client
import json
import threading
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import exceptions
from pydantic import SecretStr, ValidationError

from packages.genai import (
    GENAI_AUTH,
    GENAI_BAD_RESPONSE,
    GENAI_REFUSED,
    GENAI_UNAVAILABLE,
    ApiKeyGemini,
    GenAIError,
    GenAIResult,
    GenAISettings,
    ImagePart,
    Part,
    TextPart,
    VertexGemini,
    create_genai,
    get_genai_settings,
    reset_genai_settings_cache,
    vertex,
)
from packages.genai.vertex import IMAGE_BUDGET_S, MAX_ATTEMPTS, TIMEOUT_S, _google_request, urllib_post
from packages.testing.fixtures.genai import FakeGenAI

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}}


class FakeCreds:
    """Credentials giả: hết hạn cho tới khi `refresh`; `fail` ném lỗi google-auth chỉ định."""

    def __init__(self, *, valid: bool = True, fail: Exception | None = None, bearer: str | None = "tok") -> None:
        self.valid = valid
        self.token = bearer if valid else None
        self.fail = fail
        self._new_token = bearer
        self.refreshes: list[Any] = []

    def refresh(self, request: Any) -> None:
        self.refreshes.append(request)
        if self.fail:
            raise self.fail
        self.valid, self.token = True, self._new_token


class FakePost:
    """`post` giả: trả lần lượt các (status, body) hoặc ném ngoại lệ, ghi lại lời gọi."""

    def __init__(self, *replies: tuple[int, bytes] | Exception) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, dict[str, str], bytes, float]] = []

    def __call__(self, url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        self.calls.append((url, dict(headers), body, timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok(parts: list[dict[str, Any]], usage: dict[str, int] | None = None) -> tuple[int, bytes]:
    """Phản hồi 200 với `parts` của candidate đầu."""
    res: dict[str, Any] = {"candidates": [{"content": {"parts": parts}}]}
    if usage is not None:
        res["usageMetadata"] = usage
    return 200, json.dumps(res).encode()


def make(post: FakePost, creds: FakeCreds | None = None, sleeps: list[float] | None = None) -> VertexGemini:
    """`VertexGemini` với HTTP, sleep, transport token giả."""
    sink = sleeps if sleeps is not None else []
    return VertexGemini(
        creds or FakeCreds(), project="p1", model="m1", post=post, sleep=sink.append, google_request=lambda: "REQ"
    )


def test_request_body_and_headers() -> None:
    post = FakePost(ok([{"text": '{"a": 1}'}], {"promptTokenCount": 11, "candidatesTokenCount": 7}))
    parts: list[Part] = [TextPart("xin chào"), ImagePart(b"\x89PNG", "image/png")]
    res = make(post).generate_json(parts, SCHEMA, thinking="medium")
    assert res.data == {"a": 1}
    assert (res.input_tokens, res.output_tokens) == (11, 7)
    assert res.seconds >= 0
    url, headers, body, timeout = post.calls[0]
    assert url == (
        "https://aiplatform.googleapis.com/v1/projects/p1/locations/global/publishers/google/models/m1:generateContent"
    )
    assert headers == {"Content-Type": "application/json", "Authorization": "Bearer tok"}
    assert timeout == TIMEOUT_S
    sent = json.loads(body)
    assert sent["contents"] == [
        {
            "role": "user",
            "parts": [
                {"text": "xin chào"},
                {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(b"\x89PNG").decode()}},
            ],
        }
    ]
    cfg = sent["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert cfg["responseJsonSchema"] == SCHEMA
    assert cfg["thinkingConfig"] == {"thinkingLevel": "MEDIUM"}


def test_thought_parts_skipped_and_text_joined() -> None:
    post = FakePost(ok([{"text": "nghĩ...", "thought": True}, {"text": '{"a":'}, {"text": " 2}"}]))
    res = make(post).generate_json([TextPart("x")], SCHEMA)
    assert res.data == {"a": 2}
    assert (res.input_tokens, res.output_tokens) == (0, 0)
    assert json.loads(post.calls[0][2])["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}


def test_retry_then_success_with_backoff() -> None:
    sleeps: list[float] = []
    post = FakePost((429, b"quota"), OSError("reset"), ok([{"text": "{}"}]))
    res = make(post, sleeps=sleeps).generate_json([TextPart("x")], SCHEMA)
    assert res.data == {}
    assert sleeps == [2.0, 4.0]
    assert len(post.calls) == 3


def test_retry_exhaustion_unavailable() -> None:
    post = FakePost(*[(500, b"boom")] * MAX_ATTEMPTS)
    with pytest.raises(GenAIError) as err:
        make(post).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == GENAI_UNAVAILABLE
    assert len(post.calls) == MAX_ATTEMPTS


@pytest.mark.parametrize("status", [401, 403])
def test_auth_status_no_retry(status: int) -> None:
    post = FakePost((status, b"denied"))
    with pytest.raises(GenAIError) as err:
        make(post).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == GENAI_AUTH
    assert len(post.calls) == 1


@pytest.mark.parametrize(
    "reply",
    [
        (400, b"bad schema"),
        (200, b"not json"),
        (200, b'{"candidates": []}'),
        (200, b'{"promptFeedback": {"blockReason": "SAFETY"}}'),
        ok([{"text": "không phải json"}]),
        ok([{"text": "[1, 2]"}]),
    ],
)
def test_bad_response(reply: tuple[int, bytes]) -> None:
    with pytest.raises(GenAIError) as err:
        make(FakePost(reply)).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == GENAI_BAD_RESPONSE


def test_token_refresh_when_expired_once() -> None:
    creds = FakeCreds(valid=False, bearer="new")
    post = FakePost(ok([{"text": "{}"}]), ok([{"text": "{}"}]))
    gem = make(post, creds)
    gem.generate_json([TextPart("x")], SCHEMA)
    gem.generate_json([TextPart("x")], SCHEMA)
    assert creds.refreshes == ["REQ"]
    assert post.calls[0][1]["Authorization"] == "Bearer new"


@pytest.mark.parametrize(
    ("fail", "code"),
    [
        (exceptions.RefreshError("no"), GENAI_AUTH),  # type: ignore[no-untyped-call]
        (exceptions.TransportError("down"), GENAI_UNAVAILABLE),  # type: ignore[no-untyped-call]
    ],
)
def test_token_refresh_failure(fail: Exception, code: str) -> None:
    with pytest.raises(GenAIError) as err:
        make(FakePost(), FakeCreds(valid=False, fail=fail)).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == code


def test_missing_token_is_auth() -> None:
    with pytest.raises(GenAIError) as err:
        make(FakePost(), FakeCreds(bearer=None)).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == GENAI_AUTH
    assert str(err.value) == "GENAI_AUTH: không có token"
    assert str(GenAIError(GENAI_AUTH)) == GENAI_AUTH


# --- lớp HTTP mặc định, trên máy chủ 127.0.0.1 -----------------------------------------------------


@pytest.fixture
def local_server() -> Iterator[str]:
    """Máy chủ HTTP cục bộ: `/ok` trả 200 + vọng lại thân, đường khác trả 503."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            code = 200 if self.path == "/ok" else 503
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_urllib_post_ok_and_http_error(local_server: str) -> None:
    assert urllib_post(f"{local_server}/ok", {"X": "1"}, b"abc", 5) == (200, b"abc")
    assert urllib_post(f"{local_server}/down", {}, b"zz", 5) == (503, b"zz")


def test_google_request_transport() -> None:
    from google.auth.transport.urllib3 import Request

    assert isinstance(_google_request(), Request)


# --- settings + create_genai -------------------------------------------------------------------------


def sa_json(project_id: str | None = "proj-sa") -> str:
    """Khoá service account giả (RSA sinh tại chỗ) — không bao giờ gọi mạng."""
    pem = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        .decode()
    )
    info: dict[str, str] = {
        "type": "service_account",
        "private_key_id": "k1",
        "private_key": pem,
        "client_email": "sa@proj.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    if project_id:
        info["project_id"] = project_id
    return json.dumps(info)


def settings(sa: str | None, project: str | None = None, key: str | None = None) -> GenAISettings:
    """`GenAISettings` dựng thẳng, không qua môi trường."""
    return GenAISettings(
        design_director_vertex_sa_json=SecretStr(sa) if sa is not None else None,
        design_director_vertex_project=project,
        design_director_gemini_api_key=SecretStr(key) if key is not None else None,
    )


@pytest.mark.parametrize("sa", [None, "", "   "])
def test_create_genai_none_without_key(sa: str | None) -> None:
    assert create_genai(settings(sa)) is None


def test_create_genai_builds_vertex() -> None:
    gem = create_genai(settings(sa_json()))
    assert isinstance(gem, VertexGemini)
    assert "/projects/proj-sa/" in gem._url
    assert "/models/gemini-3.8-flash:" in gem._url
    gem2 = create_genai(settings(sa_json(None), project="proj-env"))
    assert isinstance(gem2, VertexGemini)
    assert "/projects/proj-env/" in gem2._url


def test_create_genai_bad_key_is_auth() -> None:
    with pytest.raises(GenAIError) as err:
        create_genai(settings('{"project_id": "p"}'))
    assert err.value.code == GENAI_AUTH


@pytest.mark.parametrize("sa", ["{not json", "[1]", '{"type": "service_account"}'])
def test_settings_reject_bad_key(sa: str) -> None:
    with pytest.raises(ValidationError):
        settings(sa)


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESIGN_DIRECTOR_VERTEX_SA_JSON", '{"project_id": "p9"}')
    monkeypatch.setenv("DESIGN_DIRECTOR_MODEL", "m9")
    monkeypatch.delenv("DESIGN_DIRECTOR_VERTEX_PROJECT", raising=False)
    monkeypatch.setenv("DESIGN_DIRECTOR_GEMINI_API_KEY", " k9 ")
    reset_genai_settings_cache()
    try:
        got = get_genai_settings()
        assert (got.project(), got.design_director_model) == ("p9", "m9")
        assert got.api_key() == "k9"
        assert get_genai_settings() is got
    finally:
        reset_genai_settings_cache()


# --- khoá Gemini API thường --------------------------------------------------------------------------

KEY = "AIza-khoa-gia"


def keyed(post: FakePost) -> ApiKeyGemini:
    """`ApiKeyGemini` với HTTP giả, không ngủ."""
    return ApiKeyGemini(KEY, model="m1", post=post, sleep=lambda _: None)


def test_api_key_request_goes_to_gemini_api() -> None:
    """Đúng địa chỉ Gemini API, khoá chỉ ở header `x-goog-api-key`."""
    post = FakePost(ok([{"text": '{"a": 1}'}]))
    assert keyed(post).generate_json([TextPart("x")], SCHEMA).data == {"a": 1}
    url, headers, body, _ = post.calls[0]
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/m1:generateContent"
    assert headers == {"Content-Type": "application/json", "x-goog-api-key": KEY}
    assert KEY not in body.decode()


def test_create_genai_prefers_the_api_key() -> None:
    """Có khoá thường thì không dùng Vertex; khoá rỗng thì về Vertex; `model` thay được."""
    plain = create_genai(settings(sa_json(), key=KEY), model="anh")
    assert isinstance(plain, ApiKeyGemini)
    assert plain._url.endswith("/models/anh:generateContent")
    assert isinstance(create_genai(settings(sa_json(), key="  ")), VertexGemini)


@pytest.mark.parametrize("status", [400, 403, 500])
def test_api_key_never_reaches_errors_or_repr(status: int) -> None:
    """Google có vọng lại khoá trong thân lỗi thì câu lỗi cũng đã che; `repr` không in khoá."""
    gem = keyed(FakePost(*[(status, f"key {KEY} not valid".encode())] * MAX_ATTEMPTS))
    with pytest.raises(GenAIError) as err:
        gem.generate_json([TextPart("x")], SCHEMA)
    assert "key *** not valid" in str(err.value)
    assert KEY not in str(err.value) + repr(gem) + repr(settings(None, key=KEY))


def test_wrong_api_key_is_auth_without_retry() -> None:
    """Khoá sai: Gemini API trả 400 kèm lý do `API_KEY_INVALID` → `GENAI_AUTH`, gọi đúng một lần."""
    post = FakePost((400, b'{"error": {"code": 400, "details": [{"reason": "API_KEY_INVALID"}]}}'))
    with pytest.raises(GenAIError) as err:
        keyed(post).generate_image([TextPart("x")])
    assert err.value.code == GENAI_AUTH
    assert len(post.calls) == 1


@pytest.mark.parametrize("bad", ["khoa co dau cach", "dong\nhai", "khoá"])
def test_settings_reject_a_malformed_api_key_without_printing_it(bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Khoá sai ký tự → lỗi lúc nạp, không in khoá (`http.client` ném lỗi có in header)."""
    monkeypatch.setenv("DESIGN_DIRECTOR_GEMINI_API_KEY", bad)
    with pytest.raises(ValidationError) as err:
        GenAISettings()
    assert bad not in str(err.value) + repr(err.value)


def test_broken_vertex_key_is_not_printed_and_not_needed_with_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Khoá Vertex hỏng: lỗi của pydantic không kèm giá trị thô; có khoá thường thì khoá Vertex không bị xét."""
    monkeypatch.setenv("DESIGN_DIRECTOR_VERTEX_SA_JSON", "{bi-mat")
    with pytest.raises(ValidationError) as err:
        GenAISettings()
    assert "bi-mat" not in str(err.value)
    monkeypatch.setenv("DESIGN_DIRECTOR_GEMINI_API_KEY", KEY)
    assert isinstance(create_genai(GenAISettings()), ApiKeyGemini)


def test_call_stops_at_the_time_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hết trần thời gian thì thôi, không gọi thêm; lỗi đứt giữa thân được thử lại như lỗi mạng."""
    post = FakePost(http.client.IncompleteRead(b""), ok([{"text": "{}"}]))
    assert keyed(post).generate_json([TextPart("x")], SCHEMA).data == {}
    monkeypatch.setattr(vertex, "BUDGET_S", 0.0)
    with pytest.raises(GenAIError) as err:
        keyed(FakePost()).generate_json([TextPart("x")], SCHEMA)
    assert err.value.code == GENAI_UNAVAILABLE


# --- tạo ảnh -----------------------------------------------------------------------------------------


def blob(data: bytes, mime: str = "image/jpeg") -> dict[str, Any]:
    """Một phần `inlineData` của đáp án."""
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}


def test_generate_image_request_and_answer() -> None:
    """Thân xin ảnh 2K không có schema JSON; lấy ảnh thật, bỏ ảnh nháp `thought` và chữ."""
    post = FakePost(ok([{**blob(b"nhap"), "thought": True}, {"text": "đây"}, blob(b"that")]))
    got = keyed(post).generate_image([TextPart("đẹp"), ImagePart(b"vao", "image/png")])
    assert got == ImagePart(b"that", "image/jpeg")
    _, _, body, timeout = post.calls[0]
    sent = json.loads(body)
    assert sent["contents"][0]["parts"] == [{"text": "đẹp"}, blob(b"vao", "image/png")]
    assert sent["generationConfig"] == {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"imageSize": "2K"}}
    assert TIMEOUT_S < timeout <= IMAGE_BUDGET_S


@pytest.mark.parametrize(
    ("raw", "code", "reason"),
    [
        (b'{"promptFeedback": {"blockReason": "SAFETY"}}', GENAI_REFUSED, "SAFETY"),
        (b'{"candidates": [{"finishReason": "IMAGE_SAFETY"}]}', GENAI_REFUSED, "IMAGE_SAFETY"),
        (ok([{"text": "tôi không thể"}])[1], GENAI_REFUSED, "không nêu lý do"),
        (b"khong phai json", GENAI_BAD_RESPONSE, "sai dạng"),
        (b"[1]", GENAI_BAD_RESPONSE, "sai dạng"),
        (ok([{"inlineData": {"mimeType": "image/png", "data": "@@"}}])[1], GENAI_BAD_RESPONSE, "sai dạng"),
    ],
)
def test_generate_image_without_an_image(raw: bytes, code: str, reason: str) -> None:
    """Bị chặn hay chỉ trả chữ → `GENAI_REFUSED` kèm lý do; đáp án sai dạng → `GENAI_BAD_RESPONSE`."""
    with pytest.raises(GenAIError) as err:
        keyed(FakePost((200, raw))).generate_image([TextPart("x")])
    assert err.value.code == code
    assert reason in str(err.value)


# --- FakeGenAI ---------------------------------------------------------------------------------------


def test_fake_genai_queue_and_calls(fake_genai: FakeGenAI) -> None:
    result = GenAIResult({"b": 1}, 3, 4, 0.5)
    fake_genai.queue({"a": 1}, result, GenAIError(GENAI_UNAVAILABLE))
    parts = [TextPart("x")]
    assert fake_genai.generate_json(parts, SCHEMA).data == {"a": 1}
    assert fake_genai.generate_json(parts, SCHEMA, thinking="medium") is result
    with pytest.raises(GenAIError):
        fake_genai.generate_json(parts, SCHEMA)
    with pytest.raises(AssertionError):
        fake_genai.generate_json(parts, SCHEMA)
    assert [c.thinking for c in fake_genai.calls] == ["low", "medium", "low", "low"]
    assert fake_genai.calls[0].parts == (TextPart("x"),)


def test_fake_genai_image(fake_genai: FakeGenAI) -> None:
    """Lượt ảnh lấy `ImagePart` trong cùng hàng đợi và cũng được ghi lại."""
    picture = ImagePart(b"x", "image/png")
    assert fake_genai.queue(picture).generate_image([TextPart("y")]) is picture
    assert fake_genai.calls[0].parts == (TextPart("y"),)
