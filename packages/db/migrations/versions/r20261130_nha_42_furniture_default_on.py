"""furniture_default_on

Revision ID: r20261130_nha_42
Revises: r20261125_nha_06b
Create Date: 2026-11-30 15:52:00.655896+00:00

NHA-42 (thay `r20261103_furn_default_on` của PR #45, nối trên head cũ): chủ dự án bật nhận diện đồ đạc làm mặc
định. Chỉ đổi mặc định phía server của `project_settings.detect_furniture` sang `true` (chỉ sửa catalog); dòng đã
lưu giữ nguyên lựa chọn.
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "r20261130_nha_42"
down_revision: str | Sequence[str] | None = "r20261125_nha_06b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "project_settings"


def upgrade() -> None:
    """Dòng tạo mới nhận `true` khi không ghi rõ."""
    op.alter_column(TABLE, "detect_furniture", server_default=sa.true())


def downgrade() -> None:
    """Trả mặc định `false` như QT-FURN-TOGGLE."""
    op.alter_column(TABLE, "detect_furniture", server_default=sa.false())
