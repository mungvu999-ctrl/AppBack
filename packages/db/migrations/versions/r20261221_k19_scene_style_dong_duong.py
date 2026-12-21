"""scene_style_dong_duong

Revision ID: r20261221_k19
Revises: r20261205_m1_01
Create Date: 2026-12-21 06:21:56.445080+00:00
# contract: CHECK scene_style phải thay (drop + create) để nhận thêm 'dong-duong'

K19: thêm phong cách cảnh `dong-duong` (biệt thự Đông Dương) vào CHECK `project_settings.scene_style`.
Postgres không sửa biểu thức CHECK tại chỗ nên bỏ rồi dựng lại (khuôn `r20261203_qa_office`); tập rộng hơn
nên mọi dòng cũ vẫn đạt. Lùi: dòng `dong-duong` về `go-am` (nền của concept `indochine` trước K19) rồi dựng
lại CHECK cũ — mất phong cách Đông Dương, cài đặt khác giữ nguyên.
"""

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "r20261221_k19"
down_revision: str | Sequence[str] | None = "r20261205_m1_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "project_settings"
CHECK_NAME: Final = "ck_project_settings_scene_style_values"
OLD_STYLES: Final = ("am-ap", "hien-dai-sang", "go-am", "toi-gian", "sang-trong-toi")
NEW_STYLES: Final = (*OLD_STYLES, "dong-duong")


def _check(styles: tuple[str, ...]) -> str:
    """Biểu thức CHECK cho tập id (chép cứng ở đây, migration không nhập model)."""
    return "scene_style IS NULL OR scene_style IN (" + ", ".join(f"'{style}'" for style in styles) + ")"


def upgrade() -> None:
    """Thay CHECK bằng tập có `dong-duong`."""
    op.drop_constraint(op.f(CHECK_NAME), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK_NAME), TABLE, _check(NEW_STYLES))


def downgrade() -> None:
    """`dong-duong` → `go-am`, rồi dựng lại CHECK cũ."""
    op.drop_constraint(op.f(CHECK_NAME), TABLE, type_="check")
    op.execute("UPDATE project_settings SET scene_style = 'go-am' WHERE scene_style = 'dong-duong'")
    op.create_check_constraint(op.f(CHECK_NAME), TABLE, _check(OLD_STYLES))
