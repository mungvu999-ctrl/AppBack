"""floor_version

Revision ID: r20261202_qa_be
Revises: r20261201_nha_50
Create Date: 2026-12-02

QA-BE, expand thuần (BE-00 §6.1): `floors.version` (BUG-36) — bộ đếm khoá lạc quan (`version_id_col` của `FloorRow`).
NOT NULL + `server_default 0`: dòng cũ nhận 0, mã cũ không biết cột vẫn chèn được; không backfill.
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


def upgrade() -> None:
    """Thêm cột có `server_default 0`."""
    op.add_column(FLOORS, sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False))


def downgrade() -> None:
    """Bỏ cột (#34 lại chỉ last-write-wins)."""
    op.drop_column(FLOORS, "version")
