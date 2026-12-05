"""uploads_removed_at

Revision ID: r20261205_qa2_upload
Revises: r20261203_qa_office
Create Date: 2026-12-05

BUG-59/60 (review #184), expand thuần (BE-00 §6.1): `uploads.removed_at` timestamptz nullable — lúc người dùng gỡ
bản vẽ của tầng (`drawings/remove.py`). N7 bỏ qua lượt tải đã gỡ, N51 trả 404, nên "Xử lý lại" không đưa bản vẽ
vừa gỡ quay lại. Không đổi CHECK `status`: tập trạng thái dùng chung với `drawing_sets`. Dòng cũ `NULL` (chưa gỡ).
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "r20261205_qa2_upload"
down_revision: str | Sequence[str] | None = "r20261203_qa_office"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPLOADS: Final = "uploads"


def upgrade() -> None:
    """Thêm cột nullable; mã cũ không biết cột vẫn chèn được."""
    op.add_column(UPLOADS, sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Bỏ cột (lượt tải đã gỡ lại hiện ở N7 và chạy lại được qua N51 như trước)."""
    op.drop_column(UPLOADS, "removed_at")
