"""SHR-02 `members_update_member`: C01 C02 C03 C06 C07 C08 C17 C18 + case theo việc (C16 miễn ở `cases.toml`)."""

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.access.kinds import ActivityKind
from apps.api.project_members.tests.support import headers_of, member_role, patch_role, seed_project, updated_at
from packages.core.clock import SystemClock
from packages.core.ids import new_id
from packages.testing.factories.auth import make_user
from packages.testing.fixtures.access import activity_rows, assert_one_activity


async def test_members_update_member__C01(
    api_client: httpx.AsyncClient, db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Viewer → engineer: 200 `UserOut` có `projectRole`, vai lưu DB, một dòng nhật ký, `updatedAt` đổi.

    Người đó sửa được dự án ngay (#26 trả 200 thay vì 403).
    """
    actor, target = await make_user(db_session, role="engineer"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[target])
    edit_path = f"/api/projects/{project.id}"
    assert (await api_client.patch(edit_path, json={}, headers=headers_of(target))).status_code == 403
    before = await updated_at(db_session, project.id)
    response = await patch_role(api_client, actor, project.id, target.id, {"role": "engineer"})
    assert response.status_code == 200
    assert response.json() == {
        "id": target.id,
        "email": target.email,
        "name": target.name,
        "role": "viewer",
        "projectRole": "engineer",
    }
    assert await member_role(db_session, project.id, target.id) == "engineer"
    await assert_one_activity(
        db_sessionmaker, actor_id=actor.id, kind=ActivityKind.MEMBER_ROLE_CHANGE, object_code=target.id
    )
    assert await updated_at(db_session, project.id) != before
    assert (await api_client.patch(edit_path, json={}, headers=headers_of(target))).status_code == 200


@pytest.mark.parametrize("bad_body", [{"role": 7}, {"role": "admin"}, {}])
async def test_members_update_member__C02(
    api_client: httpx.AsyncClient, db_session: AsyncSession, bad_body: dict[str, Any]
) -> None:
    """`role` sai kiểu, ngoài tập `engineer|viewer`, hay vắng → 422 `VALIDATION`."""
    actor, target = await make_user(db_session, role="admin"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[target])
    response = await patch_role(api_client, actor, project.id, target.id, bad_body)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION")


async def test_members_update_member__C03(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Thân có khoá lạ → 422 `VALIDATION`, vai không đổi."""
    actor, target = await make_user(db_session, role="admin"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[target])
    response = await patch_role(api_client, actor, project.id, target.id, {"role": "engineer", "lạ": 1})
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION")
    assert await member_role(db_session, project.id, target.id) is None


async def test_members_update_member__C06(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Admin hệ thống không là thành viên → 404 `project`."""
    owner, outsider = await make_user(db_session, role="engineer"), await make_user(db_session, role="admin")
    project = await seed_project(db_session, owner=owner)
    response = await patch_role(api_client, outsider, project.id, owner.id, {"role": "viewer"})
    assert (response.status_code, response.json()["resource"]) == (404, "project")


async def test_members_update_member__C07(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """Viewer là thành viên (tự nâng mình) → 403."""
    owner, viewer = await make_user(db_session, role="engineer"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=owner, members=[viewer])
    response = await patch_role(api_client, viewer, project.id, viewer.id, {"role": "engineer"})
    assert (response.status_code, response.json()["code"]) == (403, "FORBIDDEN")


async def test_members_update_member__C08(
    api_client: httpx.AsyncClient, db_session: AsyncSession, fake_clock: Any
) -> None:
    """Dự án xoá mềm → 404 `project`; người không là thành viên, id sai mẫu, id không có người → 404 `member`."""
    owner, stranger = await make_user(db_session, role="admin"), await make_user(db_session)
    dead = await seed_project(db_session, owner=owner, deleted_at=fake_clock.now())
    live = await seed_project(db_session, owner=owner)
    gone = await patch_role(api_client, owner, dead.id, owner.id, {"role": "viewer"})
    assert (gone.status_code, gone.json()["resource"]) == (404, "project")
    for user_id in (stranger.id, "khong-phai-id", new_id("usr", SystemClock())):
        missing = await patch_role(api_client, owner, live.id, user_id, {"role": "viewer"})
        assert (missing.status_code, missing.json()["resource"]) == (404, "member"), user_id


async def test_members_update_member__C17(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    """`role: null` (theo vai hệ thống) → vắng khoá `projectRole`, DB lưu `NULL`; chưa có ảnh → vắng `avatarUrl`."""
    actor, target = await make_user(db_session, role="admin"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[target])
    await patch_role(api_client, actor, project.id, target.id, {"role": "engineer"})
    body = (await patch_role(api_client, actor, project.id, target.id, {"role": None})).json()
    assert "projectRole" not in body
    assert "avatarUrl" not in body
    assert await member_role(db_session, project.id, target.id) is None


async def test_members_update_member__C18(
    api_client: httpx.AsyncClient, db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Nhật ký ghi `actor_id` người gọi, `object_code` người bị đổi vai, `project_id` và email đúng."""
    actor, target = await make_user(db_session, role="admin"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[target])
    await patch_role(api_client, actor, project.id, target.id, {"role": "engineer"})
    rows = await activity_rows(db_sessionmaker, kind=ActivityKind.MEMBER_ROLE_CHANGE)
    assert [(r.actor_id, r.object_code, r.project_id, r.object_label) for r in rows] == [
        (actor.id, target.id, project.id, target.email)
    ]


async def test_members_update_member__last_editor(
    api_client: httpx.AsyncClient, db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Người sửa cuối tự hạ xuống viewer (còn viewer khác) → 422 `MEMBER_LAST_EDITOR`, vai và nhật ký không đổi."""
    actor, viewer = await make_user(db_session, role="engineer"), await make_user(db_session, role="viewer")
    project = await seed_project(db_session, owner=actor, members=[viewer])
    response = await patch_role(api_client, actor, project.id, actor.id, {"role": "viewer"})
    assert (response.status_code, response.json()["code"]) == (422, "MEMBER_LAST_EDITOR")
    assert await member_role(db_session, project.id, actor.id) is None
    assert await activity_rows(db_sessionmaker, kind=ActivityKind.MEMBER_ROLE_CHANGE) == []


async def test_members_update_member__demote_with_other_editor(
    api_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Hạ một kỹ sư xuống viewer khi còn người sửa khác → 200, người đó mất quyền sửa ngay."""
    actor, other = await make_user(db_session, role="engineer"), await make_user(db_session, role="engineer")
    project = await seed_project(db_session, owner=actor, members=[other])
    response = await patch_role(api_client, actor, project.id, other.id, {"role": "viewer"})
    assert (response.status_code, response.json()["projectRole"]) == (200, "viewer")
    edit = await api_client.patch(f"/api/projects/{project.id}", json={}, headers=headers_of(other))
    assert edit.status_code == 403


async def test_members_update_member__admin_stays_editor(
    api_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Admin hệ thống là người sửa duy nhất vẫn đặt được vai viewer: admin luôn sửa được (`_is_editor`)."""
    admin = await make_user(db_session, role="admin")
    project = await seed_project(db_session, owner=admin)
    response = await patch_role(api_client, admin, project.id, admin.id, {"role": "viewer"})
    assert (response.status_code, response.json()["projectRole"]) == (200, "viewer")
