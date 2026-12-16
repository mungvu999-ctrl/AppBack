"""project_settings_office_building_type

Revision ID: r20261203_qa_office
Revises: r20261203_qa_ai
Create Date: 2026-12-03
# contract: CHECK building_type phải thay (drop + create) để nhận thêm 'office'

BUG-58 (E2E-07): thêm loại công trình `office` (Văn phòng) vào CHECK `building_type`. Postgres không sửa
biểu thức CHECK tại chỗ nên bỏ rồi dựng lại (khuôn `r20261024_fe3d_roof`); tập rộng hơn nên mọi dòng cũ vẫn
đạt, không quét dữ liệu nào bị từ chối. Lùi: dòng `office` về
`other` (gần nghĩa nhất trong tập cũ) rồi dựng lại CHECK cũ — mất nhãn Văn phòng, dòng vẫn nguyên.
"""

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "r20261203_qa_office"
down_revision: str | None = "r20261203_qa_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "project_settings"
CHECK_NAME: Final = "ck_project_settings_building_type_values"
OLD_VALUES: Final = "building_type IN ('residential', 'commercial', 'industrial', 'mixed', 'other')"
NEW_VALUES: Final = "building_type IN ('residential', 'commercial', 'industrial', 'office', 'mixed', 'other')"


def upgrade() -> None:
    """Thay CHECK bằng tập có `office`."""
    op.drop_constraint(op.f(CHECK_NAME), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK_NAME), TABLE, NEW_VALUES)


def downgrade() -> None:
    """`office` → `other`, rồi dựng lại CHECK cũ."""
    op.drop_constraint(op.f(CHECK_NAME), TABLE, type_="check")
    op.execute("UPDATE project_settings SET building_type = 'other' WHERE building_type = 'office'")
    op.create_check_constraint(op.f(CHECK_NAME), TABLE, OLD_VALUES)
