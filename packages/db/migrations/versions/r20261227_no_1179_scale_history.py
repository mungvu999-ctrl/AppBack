"""scale_history

Revision ID: r20261227_no_1179
Revises: r20261223_mau_01
Create Date: 2026-12-27 12:00:00.000000+00:00

NO-1179, expand thuần (BE-00 §6.1): `floor_documents.scale_history` (JSONB, NULL = không có gì để hoàn tác) giữ các lần
người đổi tỉ lệ và id mục lần ấy giữ nguyên mm. Không backfill: lần hiệu chỉnh trước revision này không ghi lại nó đã
co giãn mục nào, nên hoàn tác chúng vẫn theo luật cũ.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "r20261227_no_1179"
down_revision: str | Sequence[str] | None = "r20261223_mau_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Thêm cột nullable: mã cũ còn chạy song song không đọc cũng không ghi nó."""
    op.add_column("floor_documents", sa.Column("scale_history", postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    """Bỏ cột: mất khả năng hoàn tác các lần đổi tỉ lệ đã ghi; hình học và tỉ lệ giữ nguyên."""
    op.drop_column("floor_documents", "scale_history")
