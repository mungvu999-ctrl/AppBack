"""Route N47-N48 của AI chọn phong cách và `scene-photo` (tạo ảnh đẹp); router mỏng, nghiệp vụ ở `service.py`,
`photo.py`.

`discover_routers()` tự nạp `ROUTERS` của module này. N47 chỉ đòi là thành viên; N48 đòi
`project.settings.edit` như đổi `sceneStyle` ở N6 (viewer → 403); người ngoài → 404 (K08).
`scene-photo` cùng quyền với N48.
N48 `idempotency="off"` như N42: gửi lặp cùng thân tự dùng lại concept cùng `input_key`.
"""

import logging
from typing import Annotated, Final

from fastapi import Depends
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import Response

from apps.api.core.deps import ClockDep, CurrentPrincipal, DbSession
from apps.api.core.routing import protected_router, route_options
from apps.api.design_director import service
from apps.api.design_director.photo import PHOTO_BODY_LIMIT, render_photo
from apps.api.design_director.schemas import DesignConcept, DesignConceptState, RenderPhotoIn, SelectDesignConceptIn
from apps.api.design_director.settings import DesignDirectorSettings, get_design_director_settings
from apps.api.projects.access import require_project
from packages.genai import GenAI, create_genai, get_genai_settings

_log: Final = logging.getLogger(__name__)

router = protected_router(tags=["design_director"])
ROUTERS: Final = (router,)

_edit_gate: Final = Depends(require_project("project.settings.edit"))
_member_gate: Final = Depends(require_project())
DirectorSettings = Annotated[DesignDirectorSettings, Depends(get_design_director_settings)]


async def photo_genai(settings: DirectorSettings) -> GenAI | None:
    """Cổng tạo ảnh, hay `None` khi tính năng tắt hoặc khoá sai dạng (ghi log, lỗi không kèm khoá).

    Test thay bằng `FakeGenAI` qua `dependency_overrides`.
    """
    if not settings.photo_available:
        return None
    try:
        genai = get_genai_settings()
    except ValidationError as exc:
        _log.error("design_director_key_invalid", extra={"error": str(exc)})
        return None
    return create_genai(genai, model=genai.design_director_photo_model)


_BINARY: Final = {"schema": {"type": "string", "format": "binary"}}


@router.get("/projects/{project_id}/design-concept", dependencies=[_member_gate])
async def design_director_read_state(project_id: str, db: DbSession, settings: DirectorSettings) -> DesignConceptState:
    """N47 — công tắc, kiểu AI đề xuất và concept đang chọn của dự án."""
    return await service.read_state(db, project_id=project_id, settings=settings)


@router.post("/projects/{project_id}/design-concept", status_code=202, dependencies=[_edit_gate])
@route_options(idempotency="off")
async def design_director_select_concept(
    project_id: str,
    body: SelectDesignConceptIn,
    db: DbSession,
    principal: CurrentPrincipal,
    clock: ClockDep,
    settings: DirectorSettings,
) -> DesignConcept:
    """N48 — 202 với concept đã chọn (mới `queued` hoặc dùng lại cùng đầu vào); 503 tắt, 429 hết hạn mức."""
    return await service.select_concept(
        db,
        project_id=project_id,
        style_id=body.style_id,
        user_id=principal.user_id,
        clock=clock,
        settings=settings,
    )


@router.post(
    "/projects/{project_id}/scene-photo",
    dependencies=[_edit_gate],
    response_class=Response,
    responses={200: {"description": "Byte ảnh", "content": {"image/png": _BINARY, "image/jpeg": _BINARY}}},
)
@route_options(body_limit=PHOTO_BODY_LIMIT, idempotency="off")
async def design_director_render_photo(
    project_id: str,
    body: RenderPhotoIn,
    request: Request,
    db: DbSession,
    clock: ClockDep,
    settings: DirectorSettings,
    genai: Annotated[GenAI | None, Depends(photo_genai)],
) -> Response:
    """Ảnh chụp cảnh 3D + câu mô tả → byte ảnh AI vẽ lại; không lưu gì. 503 tắt/hỏng/từ chối, 429 hết hạn mức."""
    return await render_photo(
        request,
        db,
        project_id=project_id,
        body=body,
        now=clock.now(),
        quota=settings.design_director_photo_daily_quota,
        genai=genai,
    )
