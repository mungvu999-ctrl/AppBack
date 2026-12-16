"""Đọc `floor_change_log`: thân 409 `VERSION_CONFLICT` (W20, B3-03 [6]), bia mộ, số chỗ sửa tay (NO-885).

FE cần biết **hiện trạng** của từng trường người khác đã đổi, không cần lịch sử: mỗi
`(entity_id, field)` chỉ một mục, mang giá trị mới nhất. `DISTINCT ON` làm việc ấy bằng
**một** truy vấn (N+1 ở đây là một tầng 3.000 tường nhân số trường). Cắt bớt thì bỏ mục
**cũ** nhất: mục mới nhất là thứ người dùng đang nhìn thấy lệch.

Phép cắt nằm trong SQL, không trong Python: một 409 ở `baseVersion 0` trên tầng đã có
~28.000 dòng nhật ký thì `LIMIT` ở Postgres trả 5.000 dòng, còn cắt ở Python phải nạp cả
28.000. `SPATIAL_CONFLICT_CHANGES_MAX` vì thế chặn **việc phải làm**, không chỉ thân trả về.

Module nhập được trong ngữ cảnh worker (BE-00 §7): không `fastapi`, không phần HTTP của
`apps.api.core`.
"""

from typing import Any, Final, cast

from sqlalchemy import ColumnElement, DateTime, Row, case, func, literal, select
from sqlalchemy import cast as cast_sql
from sqlalchemy.ext.asyncio import AsyncSession

from packages.core.errors import MISSING, SYSTEM_PIPELINE, RemoteFieldChange, VersionEntityType
from packages.db.models.drawings import UploadRow
from packages.db.models.spatial import FloorChangeLogRow
from packages.domain.rules_ai import Removed
from packages.domain.spatial import DELETED, Point, Segment, vertex_id

_COLUMNS = (
    FloorChangeLogRow.id,
    FloorChangeLogRow.revision,
    FloorChangeLogRow.entity_id,
    FloorChangeLogRow.entity_type,
    FloorChangeLogRow.field,
    FloorChangeLogRow.value,
    FloorChangeLogRow.removed,
    FloorChangeLogRow.changed_at,
    FloorChangeLogRow.changed_by,
    FloorChangeLogRow.changed_by_name,
)
"""Đúng các cột `RemoteFieldChange` cần: thực thể ORM kéo theo cả dòng và một identity map vô ích."""


async def remote_changes_since(
    db: AsyncSession, *, floor_pk: int, base_revision: int, limit: int
) -> tuple[RemoteFieldChange, ...]:
    """Thay đổi của tầng sau `base_revision`, mỗi trường một mục, sắp theo `(revision, id)` tăng.

    Giữ `limit` mục **mới nhất**: `DISTINCT ON` là subquery, `ORDER BY revision DESC, id DESC
    LIMIT` cắt ngay trong SQL, rồi `reversed` đưa về thứ tự `(revision, id)` **tăng** của dây.
    `max(limit, 0)` vì `LIMIT` âm là lỗi SQL, còn `limit == 0` phải ra rỗng.

    Dòng `removed` (trường bị gỡ, thực thể bị xoá) ra `MISSING` chứ không `None`:
    `RemoteFieldChange` cấm `None` và dây W20 vắng khoá `value`.
    """
    newest = (
        select(*_COLUMNS)
        .where(FloorChangeLogRow.floor_pk == floor_pk, FloorChangeLogRow.revision > base_revision)
        .distinct(FloorChangeLogRow.entity_id, FloorChangeLogRow.field)
        .order_by(
            FloorChangeLogRow.entity_id,
            FloorChangeLogRow.field,
            FloorChangeLogRow.revision.desc(),
            FloorChangeLogRow.id.desc(),
        )
        .subquery()
    )
    newest_first = select(newest).order_by(newest.c.revision.desc(), newest.c.id.desc()).limit(max(limit, 0))
    rows = (await db.execute(newest_first)).all()
    return tuple(_change(row) for row in reversed(rows))


def _change(row: Row[Any]) -> RemoteFieldChange:
    """Một dòng nhật ký → mục W20; `changed_at` là `timestamptz` nên đã có múi giờ UTC."""
    return RemoteFieldChange(
        entity_id=row.entity_id,
        # CHECK `ck_floor_change_log_entity_type` giữ tập giá trị; đây chỉ là cầu kiểu tĩnh.
        entity_type=cast("VersionEntityType", row.entity_type),
        field=row.field,
        value=MISSING if row.removed else row.value,
        changed_at=row.changed_at,
        changed_by=row.changed_by,
        changed_by_name=row.changed_by_name,
    )


async def human_removals(db: AsyncSession, *, floor_pk: int) -> Removed:
    """Tường/phòng người đã xoá kèm hình học cuối — "bia mộ" để lượt pipeline không dựng lại (H2 Phase 0).

    Bia mộ hết hạn khi tầng gỡ bản vẽ (`since_drawing_removal`): lượt gỡ xoá sạch lớp dưới tên người gỡ (NO-885), nên
    không có mốc này thì mọi tường của bản vẽ cũ thành bia mộ và tải lại cùng bản vẽ ra tầng trống; bia mộ cũ hơn cũng
    chỉ nói về hình học của bản vẽ đã gỡ. Hai truy vấn, không N+1. Một: dòng **mới nhất** mỗi id tường/phòng
    (`DISTINCT ON (entity_id)`), giữ id mà dòng đó là `__deleted__` do người ghi — xoá rồi ghi lại cùng id
    thì dòng mới nhất không còn là `__deleted__`. Hai: giá trị mới nhất của `x`/`y` hai đầu
    tường và `outline` của phòng (index `(floor_pk, entity_id, field, revision)`). Lịch gộp
    chỉ xoá dòng đã bị dòng mới hơn cùng `(entity_id, field)` che, nên cả hai còn sau gộp.
    Thiếu dữ liệu hình học thì bỏ mục đó; id còn sống không lọc ở đây (merge lọc).
    """
    newest = (
        select(
            FloorChangeLogRow.entity_id,
            FloorChangeLogRow.entity_type,
            FloorChangeLogRow.field,
            FloorChangeLogRow.changed_by,
        )
        .where(
            FloorChangeLogRow.floor_pk == floor_pk,
            FloorChangeLogRow.entity_type.in_(("wall", "room")),
            since_drawing_removal(floor_pk),
        )
        .distinct(FloorChangeLogRow.entity_id)
        .order_by(FloorChangeLogRow.entity_id, FloorChangeLogRow.revision.desc(), FloorChangeLogRow.id.desc())
        .subquery()
    )
    deleted = (
        await db.execute(
            select(newest.c.entity_id, newest.c.entity_type)
            .where(newest.c.field == DELETED, newest.c.changed_by != SYSTEM_PIPELINE)
            .order_by(newest.c.entity_id)
        )
    ).all()
    if not deleted:
        return Removed()
    wall_ids = [row.entity_id for row in deleted if row.entity_type == "wall"]
    room_ids = [row.entity_id for row in deleted if row.entity_type == "room"]
    keys = [vertex_id(wall_id, end) for wall_id in wall_ids for end in ("start", "end")] + room_ids
    values = (
        await db.execute(
            select(FloorChangeLogRow.entity_id, FloorChangeLogRow.field, FloorChangeLogRow.value)
            .where(
                FloorChangeLogRow.floor_pk == floor_pk,
                FloorChangeLogRow.entity_id.in_(keys),
                FloorChangeLogRow.field.in_(("x", "y", "outline")),
                FloorChangeLogRow.removed.is_(False),
            )
            .distinct(FloorChangeLogRow.entity_id, FloorChangeLogRow.field)
            .order_by(
                FloorChangeLogRow.entity_id,
                FloorChangeLogRow.field,
                FloorChangeLogRow.revision.desc(),
                FloorChangeLogRow.id.desc(),
            )
        )
    ).all()
    latest: dict[tuple[str, str], Any] = {(row.entity_id, row.field): row.value for row in values}
    return Removed(
        walls=tuple(
            (wall_id, Segment(start=start, end=end))
            for wall_id in wall_ids
            if (start := _vertex(latest, vertex_id(wall_id, "start"))) is not None
            and (end := _vertex(latest, vertex_id(wall_id, "end"))) is not None
        ),
        rooms=tuple(
            (room_id, tuple(Point.model_validate(point) for point in latest[(room_id, "outline")]))
            for room_id in room_ids
            if (room_id, "outline") in latest
        ),
    )


def _vertex(latest: dict[tuple[str, str], Any], key: str) -> Point | None:
    """Đầu tường từ giá trị mới nhất của `x` và `y`; thiếu một trong hai → `None`."""
    x, y = latest.get((key, "x")), latest.get((key, "y"))
    return None if x is None or y is None else Point(x=x, y=y)


_VERTEX_OWNER: Final = r"^V-(.+)-(start|end)$"
"""`vertex_id` → id tường chủ: hai đầu tường là một chỗ sửa với tường đó, không phải ba."""

_NEVER: Final = cast_sql(literal("-infinity"), DateTime(timezone=True))
"""Mốc của tầng chưa gỡ bản vẽ lần nào: mọi dòng nhật ký đều "sau" nó."""


def since_drawing_removal(floor_pk: int) -> ColumnElement[bool]:
    """Điều kiện dòng nhật ký ghi **sau** lần gỡ bản vẽ gần nhất của tầng (tầng chưa gỡ lần nào: mọi dòng).

    Mốc là `max(uploads.removed_at)` của tầng. Lượt gỡ ghi nhật ký xoá sạch với `changed_at` **bằng** `removed_at`
    (`apps/api/drawings/remove.py` dùng một thời điểm cho cả hai), nên điều kiện `>` loại cả lượt xoá đó.
    """
    boundary = select(func.max(UploadRow.removed_at)).where(UploadRow.floor_pk == floor_pk).scalar_subquery()
    return FloorChangeLogRow.changed_at > func.coalesce(boundary, _NEVER)


async def manual_edit_count(db: AsyncSession, *, floor_pk: int) -> int:
    """Số thực thể người đã chạm (`changed_by` khác `system:pipeline`) kể từ lần gỡ bản vẽ gần nhất của tầng.

    Đó là số "chỗ sửa tay sẽ mất" khi gỡ bản vẽ (NO-885): lượt gỡ xoá sạch mọi thực thể có nhật ký (tường, ô mở, phòng,
    nội thất, mái, kích thước), còn bia mộ người xoá thì hết hạn cùng lượt gỡ (`human_removals`). Thực thể đếm một lần
    dù sửa nhiều trường; đầu tường (`V-<tường>-start|end`) quy về tường chủ. Một truy vấn trên index `(floor_pk, …)`.
    """
    owner = case(
        (
            FloorChangeLogRow.entity_type == "vertex",
            func.regexp_replace(FloorChangeLogRow.entity_id, _VERTEX_OWNER, r"\1"),
        ),
        else_=FloorChangeLogRow.entity_id,
    )
    stmt = select(func.count(func.distinct(owner))).where(
        FloorChangeLogRow.floor_pk == floor_pk,
        FloorChangeLogRow.changed_by != SYSTEM_PIPELINE,
        since_drawing_removal(floor_pk),
    )
    return int((await db.execute(stmt)).scalar_one())
