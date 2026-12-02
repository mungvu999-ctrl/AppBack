"""floor_version_unreviewed

Revision ID: r20261202_qa_be
Revises: r20261201_nha_50
Create Date: 2026-12-02

QA-BE, expand thuần (BE-00 §6.1), hai cột NOT NULL + `server_default 0` (dòng cũ nhận 0, mã cũ không biết cột vẫn
chèn được; không backfill):
- `floors.version` (BUG-36) — phiên bản các trường người dùng sửa của tầng (#34, #13 tăng tường minh);
- `project_floor_summaries.unreviewed_total` (BUG-29) — mục AI chưa duyệt của tầng. Dòng cũ 0 tới lượt ghi hay lượt
  đối chiếu (`recount_floor`) kế tiếp, nên trạng thái "xong" của dự án cũ giữ luật chỉ-tường tới lúc đó.
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "r20261202_qa_be"
down_revision: str | None = "r20261201_nha_50"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FLOORS: Final = "floors"
SUMMARIES: Final = "project_floor_summaries"
CHECK_NAME: Final = "ck_project_floor_summaries_unreviewed_total_non_negative"


def upgrade() -> None:
    """Thêm hai cột có `server_default 0` và CHECK không âm của `unreviewed_total`."""
    op.add_column(FLOORS, sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.add_column(SUMMARIES, sa.Column("unreviewed_total", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.create_check_constraint(op.f(CHECK_NAME), SUMMARIES, "unreviewed_total >= 0")


def downgrade() -> None:
    """Bỏ CHECK rồi hai cột (#34 lại chỉ last-write-wins, "xong" lại chỉ theo tường)."""
    op.drop_constraint(op.f(CHECK_NAME), SUMMARIES, type_="check")
    op.drop_column(SUMMARIES, "unreviewed_total")
    op.drop_column(FLOORS, "version")
