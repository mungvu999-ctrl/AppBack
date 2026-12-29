"""`POST …/scene-photo` (tạo ảnh đẹp, GEMINI-01) trên Postgres và Redis thật; chỉ cổng AI là `FakeGenAI`."""

import base64
import io
import struct
import unicodedata
import zlib
from typing import Any, Final

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.design_director.router import photo_genai
from apps.api.design_director.schemas import IMAGE_MAX_BYTES, PROMPT_MAX
from apps.api.design_director.settings import get_design_director_settings
from apps.api.projects.tests.test_routes_common import headers_of
from packages.db.models.auth import User
from packages.db.models.projects import Project
from packages.genai import GENAI_REFUSED, GENAI_UNAVAILABLE, ApiKeyGemini, GenAIError, ImagePart, Part, TextPart
from packages.testing.factories.auth import make_user
from packages.testing.factories.projects import make_project
from packages.testing.fixtures.design_director import TEST_QUOTA
from packages.testing.fixtures.genai import FakeGenAI

MISSING_PROJECT: Final = "prj_" + "0" * 26


def picture(kind: str = "PNG", size: tuple[int, int] = (32, 24)) -> bytes:
    """Ảnh thật nhỏ, một màu."""
    out = io.BytesIO()
    Image.new("RGB", size, (200, 180, 150)).save(out, kind)
    return out.getvalue()


def bomb() -> bytes:
    """PNG vài chục byte khai 60000 x 60000 điểm: giải nén ra là hàng GB."""
    header = b"IHDR" + struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", 13) + header + struct.pack(">I", zlib.crc32(header))
    return b"\x89PNG\r\n\x1a\n" + chunk + struct.pack(">I", 4) + b"IDAT" + b"\0" * 8


def body(data: bytes | None = None, prompt: str = "nắng chiều") -> dict[str, Any]:
    """Thân hợp lệ (ảnh PNG nhỏ khi không nêu)."""
    return {"image": base64.b64encode(picture() if data is None else data).decode(), "prompt": prompt}


def _path(project_id: str) -> str:
    """Đường của route."""
    return f"/api/projects/{project_id}/scene-photo"


async def _project(db: AsyncSession, *, viewer: bool = False) -> tuple[User, Project, list[User]]:
    """Chủ dự án (và một viewer nếu cần) đã commit."""
    owner = await make_user(db, role="engineer")
    members = [await make_user(db, role="viewer")] if viewer else []
    project = await make_project(db, owner=owner, members=members)
    await db.commit()
    return owner, project, members


@pytest.fixture
def ai(api_app: FastAPI, scene_photo_on: None) -> FakeGenAI:
    """Tính năng bật, cổng tạo ảnh là hàng đợi giả."""
    fake = FakeGenAI()
    api_app.dependency_overrides[photo_genai] = lambda: fake
    return fake


async def test_design_director_render_photo__C01(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Trả đúng byte ảnh AI vẽ, loại theo magic bytes chứ không theo lời Google, `no-store`; AI nhận prompt và ảnh."""
    owner, project, _ = await _project(db_session)
    made, sent = picture("JPEG", (64, 48)), picture()
    ai.queue(ImagePart(made, "image/png"))

    response = await api_client.post(_path(project.id), json=body(sent), headers=headers_of(owner))

    assert response.status_code == 200, response.text
    assert response.content == made
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"
    text, image = ai.calls[0].parts
    assert isinstance(text, TextPart)
    assert "nắng chiều" in text.text
    assert "giữ nguyên góc máy" in text.text
    assert image == ImagePart(sent, "image/png")


@pytest.mark.parametrize("bad", [{"prompt": ""}, {"prompt": "  "}, {"prompt": "x" * (PROMPT_MAX + 1)}, {"image": ""}])
async def test_design_director_render_photo__C02(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI, bad: dict[str, str]
) -> None:
    """Câu mô tả rỗng hay quá dài, ảnh rỗng → 422 nêu trường, không gọi AI."""
    owner, project, _ = await _project(db_session)
    response = await api_client.post(_path(project.id), json=body() | bad, headers=headers_of(owner))
    assert response.status_code == 422
    assert (response.json()["code"], response.json()["field"]) == ("VALIDATION", next(iter(bad)))
    assert not ai.calls


async def test_design_director_render_photo__C03(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Khoá lạ → 422."""
    owner, project, _ = await _project(db_session)
    response = await api_client.post(_path(project.id), json={**body(), "size": "4K"}, headers=headers_of(owner))
    assert response.status_code == 422
    assert not ai.calls


async def test_design_director_render_photo__C06(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Admin hệ thống không là thành viên → 404 `resource:"project"`."""
    _, project, _ = await _project(db_session)
    outsider = await make_user(db_session)
    await db_session.commit()
    response = await api_client.post(_path(project.id), json=body(), headers=headers_of(outsider, role="admin"))
    assert (response.status_code, response.json()["resource"]) == (404, "project")


async def test_design_director_render_photo__C07(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Thành viên `viewer` → 403, không gọi AI."""
    _, project, members = await _project(db_session, viewer=True)
    response = await api_client.post(_path(project.id), json=body(), headers=headers_of(members[0], role="viewer"))
    assert response.status_code == 403
    assert not ai.calls


async def test_design_director_render_photo__C08(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Dự án không tồn tại → 404."""
    owner, _, _ = await _project(db_session)
    response = await api_client.post(_path(MISSING_PROJECT), json=body(), headers=headers_of(owner))
    assert response.status_code == 404


async def test_design_director_render_photo__C11(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Hạn mức đếm theo chủ dự án, chung mọi dự án của họ; ảnh sai không tốn lượt; lượt AI hỏng thì có."""
    owner, project, _ = await _project(db_session)
    other = await make_project(db_session, owner=owner)
    await db_session.commit()

    async def post(project_id: str, data: bytes | None = None) -> Response:
        """Một lượt gửi bằng tài khoản chủ dự án."""
        return await api_client.post(_path(project_id), json=body(data), headers=headers_of(owner))

    assert (await post(project.id, b"rac")).status_code == 422
    ai.queue(GenAIError(GENAI_UNAVAILABLE), *[ImagePart(picture(), "image/png")] * (TEST_QUOTA - 1))
    assert [(await post(p)).status_code for p in (project.id, other.id, project.id)] == [503, 200, 200]

    refused = await post(other.id)

    assert (refused.status_code, refused.json()["code"]) == (429, "DESIGN_DIRECTOR_QUOTA")
    assert "Retry-After" in refused.headers
    assert len(ai.calls) == TEST_QUOTA


async def test_design_director_render_photo__C16(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI
) -> None:
    """Câu mô tả NFD được trim và đưa về NFC, giữ xuống dòng; ký tự đảo chiều → 422."""
    owner, project, _ = await _project(db_session)
    ai.queue(ImagePart(picture(), "image/png"))
    good = body(prompt="  " + unicodedata.normalize("NFD", "tường trắng\nmái đỏ") + " ")
    assert (await api_client.post(_path(project.id), json=good, headers=headers_of(owner))).status_code == 200
    text = ai.calls[0].parts[0]
    assert isinstance(text, TextPart)
    assert "tường trắng\nmái đỏ\n" in text.text
    bad = await api_client.post(_path(project.id), json=body(prompt="a\u202eb"), headers=headers_of(owner))
    assert (bad.status_code, bad.json()["field"]) == (422, "prompt")


@pytest.mark.parametrize(
    ("image", "code"),
    [
        ("@@@", "VALIDATION"),
        ("data:image/png;base64,AAAA", "VALIDATION"),
        ("ảnh", "VALIDATION"),
        (b"GIF89a" + b"\0" * 80, "FILE_TYPE_MISMATCH"),
        (picture()[:60], "FILE_CORRUPT"),
        (picture(size=(4097, 2)), "IMAGE_TOO_LARGE"),
        (bomb(), "IMAGE_TOO_LARGE"),
    ],
    ids=["base64", "data-url", "unicode", "gif", "cut", "side", "bomb"],
)
async def test_render_photo_refuses_a_bad_image(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI, image: str | bytes, code: str
) -> None:
    """Base64 sai, không phải PNG/JPEG, tệp cụt, cạnh quá 4096, ảnh nén bom → 422 đúng mã, không gọi AI."""
    owner, project, _ = await _project(db_session)
    payload = body() | {"image": image if isinstance(image, str) else base64.b64encode(image).decode()}
    response = await api_client.post(_path(project.id), json=payload, headers=headers_of(owner))
    assert (response.status_code, response.json()["code"]) == (422, code), response.text
    assert not ai.calls


async def test_render_photo_size_limits(db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI) -> None:
    """Đúng 6 MB và đúng 4096 px đi qua (byte dư sau ảnh vẫn là ảnh đọc được); thêm một byte → 422 `image`."""
    owner, project, _ = await _project(db_session)
    ai.queue(ImagePart(picture(), "image/png"))
    largest = picture("JPEG", (4096, 8)).ljust(IMAGE_MAX_BYTES, b"\0")
    ok = await api_client.post(_path(project.id), json=body(largest), headers=headers_of(owner))
    over = await api_client.post(_path(project.id), json=body(largest + b"\0"), headers=headers_of(owner))
    assert ok.status_code == 200, ok.text
    assert (over.status_code, over.json()["field"]) == (422, "image")


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (GenAIError(GENAI_UNAVAILABLE, "HTTP 500"), "DESIGN_DIRECTOR_PHOTO_FAILED"),
        (GenAIError(GENAI_REFUSED, "SAFETY"), "DESIGN_DIRECTOR_PHOTO_REFUSED"),
        (ImagePart(b"<html>", "text/html"), "DESIGN_DIRECTOR_PHOTO_FAILED"),
    ],
)
async def test_render_photo_ai_failure(
    db_session: AsyncSession, api_client: AsyncClient, ai: FakeGenAI, answer: GenAIError | ImagePart, code: str
) -> None:
    """AI hỏng, từ chối, hay trả thứ không phải ảnh → 503 đúng mã, không lộ câu lỗi của Google."""
    owner, project, _ = await _project(db_session)
    ai.queue(answer)
    response = await api_client.post(_path(project.id), json=body(), headers=headers_of(owner))
    assert (response.status_code, response.json()["code"]) == (503, code)
    assert "Retry-After" in response.headers
    assert "SAFETY" not in response.text
    assert "HTTP 500" not in response.text


async def test_render_photo_holds_no_connection_while_waiting(
    db_session: AsyncSession, api_app: FastAPI, api_client: AsyncClient, scene_photo_on: None
) -> None:
    """Trong lúc chờ AI, request không giữ kết nối DB nào."""
    owner, project, _ = await _project(db_session)
    held: list[int] = []

    class Watching(FakeGenAI):
        """Ghi số kết nối đang mượn đúng lúc AI được gọi."""

        def generate_image(self, parts: list[Part]) -> ImagePart:  # type: ignore[override]
            """Đếm rồi trả ảnh."""
            held.append(api_app.state.engine.pool.checkedout())
            return super().generate_image(parts)

    api_app.dependency_overrides[photo_genai] = lambda: Watching().queue(ImagePart(picture(), "image/png"))
    response = await api_client.post(_path(project.id), json=body(), headers=headers_of(owner))
    assert response.status_code == 200, response.text
    assert held == [0]


async def test_render_photo_refuses_when_disabled(
    db_session: AsyncSession, api_client: AsyncClient, design_director_on: None
) -> None:
    """Chỉ có khoá Vertex: concept bật nhưng tạo ảnh tắt → N47 `photoEnabled:false`, route 503."""
    owner, project, _ = await _project(db_session)
    state = await api_client.get(f"/api/projects/{project.id}/design-concept", headers=headers_of(owner))
    assert (state.json()["enabled"], state.json()["photoEnabled"]) == (True, False)
    response = await api_client.post(_path(project.id), json=body(), headers=headers_of(owner))
    assert (response.status_code, response.json()["code"]) == (503, "DESIGN_DIRECTOR_DISABLED")


async def test_photo_genai_uses_the_photo_model(
    db_session: AsyncSession, api_client: AsyncClient, scene_photo_on: None
) -> None:
    """Có khoá Gemini: N47 báo `photoEnabled:true`; cổng thật là `ApiKeyGemini` với mô hình tạo ảnh."""
    owner, project, _ = await _project(db_session)
    state = await api_client.get(f"/api/projects/{project.id}/design-concept", headers=headers_of(owner))
    assert state.json()["photoEnabled"] is True
    genai = await photo_genai(get_design_director_settings())
    assert isinstance(genai, ApiKeyGemini)
    assert genai._url.endswith("/models/gemini-nano-banana-3:generateContent")
