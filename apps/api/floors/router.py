"""5 route tầng (B2-03 [2], [7]).

Router **mỏng**, theo mẫu `apps/api/projects/router.py`: cổng quyền đặt ở `dependencies=`
khi kết quả không cần cho nghiệp vụ (#10, #12, #34 đã có `project_id` trên đường); #11 và
#13 phải **bind** kết quả của `require_project` vì `project_id` chỉ resolver mới suy ra
được (đường phẳng của tầng, B2-03 [5]). `request.app` đi thẳng xuống `service` để cổng
`floor.drawings` resolve theo app của request (`extensions.override` của test).
"""

import re
from typing import Annotated, Final

from fastapi import Depends, Header
from starlette.requests import Request
from starlette.responses import Response

from apps.api.core.deps import ClockDep, CurrentPrincipal, DbSession
from apps.api.core.routing import protected_router
from apps.api.floors import service
from apps.api.floors.lookup import floor_versions
from apps.api.floors.resolvers import project_of_floor, project_of_floor_list
from apps.api.floors.schemas import FloorCreateIn, FloorPatchIn, FloorReorderIn
from apps.api.projects.access import ProjectAccess, require_project
from apps.api.projects.wire import FloorOut
from packages.core.error_codes import VALIDATION

router = protected_router(tags=["floors"])
ROUTERS: Final = (router,)

FloorAccess = Annotated[ProjectAccess, Depends(require_project("layer.edit", resolver=project_of_floor))]
ListAccess = Annotated[ProjectAccess, Depends(require_project("layer.edit", resolver=project_of_floor_list))]

VERSIONS_HEADER: Final = "X-Floor-Versions"
"""BUG-36: `level_id=version` của mọi tầng trong #12, cách nhau `, ` — header chứ không phải khoá `FloorOut`, vì
`FloorSchema` của FE là `.strict()` (khoá mới trong thân làm FE hiện tại hỏng đọc)."""
_ETAG_RE: Final = re.compile(r'(?:W/)?"?([0-9]{1,9})"?')


def _if_match(raw: str | None) -> int | None:
    """`If-Match` của #34 → số `version`; vắng hay `*` → `None` (last-write-wins). `"3"`, `W/"3"`, `3` đều nhận;
    dạng khác → 422 `VALIDATION` `field: "ifMatch"` (chặn client gửi nhầm ETag lạ rồi tưởng đã được bảo vệ)."""
    if raw is None or raw.strip() == "*":
        return None
    match = _ETAG_RE.fullmatch(raw.strip())
    if match is None:
        raise VALIDATION.error(field="ifMatch")
    return int(match.group(1))


@router.post("/projects/{project_id}/floors", status_code=201, dependencies=[Depends(require_project("layer.edit"))])
async def floors_create_floor(
    project_id: str, body: FloorCreateIn, request: Request, db: DbSession, principal: CurrentPrincipal, clock: ClockDep
) -> FloorOut:
    """#10 — tạo tầng (201), hoặc khôi phục tầng xoá mềm còn trong cửa sổ."""
    return await service.create_floor(db, project_id, body, principal, clock, app=request.app)


@router.delete("/floors/{floor_id}")
async def floors_delete_floor(
    floor_id: str, request: Request, db: DbSession, principal: CurrentPrincipal, clock: ClockDep, access: FloorAccess
) -> FloorOut:
    """#11 — xoá mềm; thân là ảnh chụp ngay trước khi xoá."""
    return await service.delete_floor(db, access.project_id, floor_id, principal, clock, app=request.app)


@router.get(
    "/projects/{project_id}/floors",
    dependencies=[Depends(require_project())],
    responses={
        200: {
            "headers": {
                VERSIONS_HEADER: {
                    "description": "`<floorId>=<version>` từng tầng, cách nhau `, `; gửi lại làm `If-Match` của #34.",
                    "schema": {"type": "string"},
                }
            }
        }
    },
)
async def floors_list_floors(project_id: str, request: Request, response: Response, db: DbSession) -> list[FloorOut]:
    """#12 — mọi tầng chưa xoá của dự án, tối đa `FLOORS_MAX`; phiên bản từng tầng ở `X-Floor-Versions` (BUG-36)."""
    floors = await service.list_floors(db, project_id, app=request.app)
    versions = await floor_versions(db, project_id=project_id)
    response.headers[VERSIONS_HEADER] = ", ".join(f"{floor.id}={versions[floor.id]}" for floor in floors)
    return floors


@router.patch("/floors/reorder")
async def floors_reorder_floors(
    body: FloorReorderIn,
    request: Request,
    db: DbSession,
    principal: CurrentPrincipal,
    clock: ClockDep,
    access: ListAccess,
) -> list[FloorOut]:
    """#13 — sắp xếp lại theo `floorIds`; resolver đã kiểm hình dạng (một nguồn luật), service khoá lại và kiểm tập."""
    return await service.reorder_floors(
        db, access.project_id, access.project_name, body.floor_ids, principal, clock, app=request.app
    )


@router.patch(
    "/projects/{project_id}/floors/{floor_id}/spatial",
    dependencies=[Depends(require_project("layer.edit"))],
    responses={
        200: {
            "headers": {
                "ETag": {"description": '`"<version>"` của tầng sau lượt ghi này.', "schema": {"type": "string"}}
            }
        }
    },
)
async def floors_patch_spatial_floor(
    project_id: str,
    floor_id: str,
    body: FloorPatchIn,
    request: Request,
    response: Response,
    db: DbSession,
    principal: CurrentPrincipal,
    clock: ClockDep,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> FloorOut:
    """#34 — sửa tầng; `id` khác đường → 422 `PATH_BODY_MISMATCH`.

    BUG-36: `If-Match: "<version>"` (lấy từ `X-Floor-Versions` của #12 hay `ETag` của lượt #34 trước) lệch → 409
    `VERSION_CONFLICT` kèm `currentVersion`; vắng → last-write-wins như cũ. 200 luôn có `ETag` mới.
    """
    floor = await service.patch_floor(
        db, project_id, floor_id, body, principal, clock, app=request.app, if_match=_if_match(if_match)
    )
    versions = await floor_versions(db, project_id=project_id, level_ids=[floor_id])
    response.headers["ETag"] = f'"{versions[floor_id]}"'
    return floor
