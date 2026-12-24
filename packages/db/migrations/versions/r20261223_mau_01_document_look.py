"""document_look

Revision ID: r20261223_mau_01
Revises: r20261221_k19_house
Create Date: 2026-12-23 09:00:00.000000+00:00

MAU-01, expand thuần (BE-00 §6.1): `drawing_sets.appearance` (JSONB, NULL = chưa đọc hay không đọc được) giữ màu và
vật liệu mặt ngoài đọc từ hồ sơ; `project_settings.use_document_look` là công tắc của người dùng, mặc định bật. Không
backfill: bộ cũ có màu khi được phân tích lại.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "r20261223_mau_01"
down_revision: str | Sequence[str] | None = "r20261221_k19_house"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Thêm cột màu của bộ hồ sơ và công tắc của dự án."""
    op.add_column("drawing_sets", sa.Column("appearance", postgresql.JSONB(none_as_null=True), nullable=True))
    op.add_column(
        "project_settings",
        sa.Column("use_document_look", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    """Bỏ hai cột: mất màu đã đọc và lựa chọn tắt; mọi dữ liệu khác giữ nguyên."""
    op.drop_column("project_settings", "use_document_look")
    op.drop_column("drawing_sets", "appearance")
