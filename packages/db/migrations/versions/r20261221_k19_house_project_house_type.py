"""project_house_type

Revision ID: r20261221_k19_house
Revises: r20261221_k19
Create Date: 2026-12-21 08:51:31.844047+00:00

K19 (L6), expand thuần (BE-00 §6.1): `project_settings.house_type` — loại nhà người dùng chọn trước khi tải bản
vẽ, tách khỏi `building_type` (loại công trình của bộ luật). Cột nullable, không backfill: NULL = chưa chọn.
CHECK giới hạn 5 mã, chép cứng ở đây (migration không nhập model).
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "r20261221_k19_house"
down_revision: str | Sequence[str] | None = "r20261221_k19"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "project_settings"
CHECK_NAME: Final = "ck_project_settings_house_type_values"
HOUSE_TYPES: Final = ("nha-pho", "biet-thu", "nha-cap-4", "can-ho", "khac")


def upgrade() -> None:
    """Thêm cột nullable rồi CHECK (dòng cũ đều NULL nên CHECK đúng ngay)."""
    op.add_column(TABLE, sa.Column("house_type", sa.Text(), nullable=True))
    allowed = ", ".join(f"'{house}'" for house in HOUSE_TYPES)
    op.create_check_constraint(op.f(CHECK_NAME), TABLE, f"house_type IS NULL OR house_type IN ({allowed})")


def downgrade() -> None:
    """Bỏ CHECK rồi cột (mất loại nhà đã chọn, cài đặt khác giữ nguyên)."""
    op.drop_constraint(op.f(CHECK_NAME), TABLE, type_="check")
    op.drop_column(TABLE, "house_type")
