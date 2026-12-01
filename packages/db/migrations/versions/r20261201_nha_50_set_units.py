"""set_units

Revision ID: r20261201_nha_50
Revises: r20261125_nha_06b
Create Date: 2026-12-01

NHA-50 (NO-702), expand thuần (BE-00 §6.1): `drawing_sets.units_metric`, `units_imperial` — bằng chứng hệ đơn vị đếm
một lần cho cả bộ lúc phân tích (`drawing_set.publish`), để màn loại hình và đề xuất ngôi nhà dùng chung một quyết
định. Cột nullable, không default, không backfill: NULL = bộ phân tích trước NHA-50, đề xuất ngôi nhà đếm như cũ.
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "r20261201_nha_50"
down_revision: str | None = "r20261125_nha_06b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "drawing_sets"
COLUMNS: Final = ("units_metric", "units_imperial")


def upgrade() -> None:
    """Thêm hai cột `INTEGER NULL` (chỉ sửa catalog, không viết lại bảng)."""
    for column in COLUMNS:
        op.add_column(TABLE, sa.Column(column, sa.Integer(), nullable=True))


def downgrade() -> None:
    """Bỏ hai cột (đề xuất ngôi nhà quay về đếm hệ đơn vị trên mặt bằng + mặt cắt)."""
    for column in reversed(COLUMNS):
        op.drop_column(TABLE, column)
