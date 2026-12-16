"""pipeline_runs_step_ended_at

Revision ID: r20261203_qa_ai
Revises: r20261202_qa_be
Create Date: 2026-12-03

QA-11, expand thuần (BE-00 §6.1): `pipeline_runs.step_ended_at` JSONB nullable — `{bước: ISO giờ xong/hỏng}` mà
`record_step` ghi, cho tab Nhật ký nêu mốc từng bước. Dòng cũ `NULL` (không backfill: không có nguồn giờ từng bước).
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "r20261203_qa_ai"
down_revision: str | None = "r20261202_qa_be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PIPELINE_RUNS: Final = "pipeline_runs"


def upgrade() -> None:
    """Thêm cột JSONB nullable; mã cũ không biết cột vẫn chèn được."""
    op.add_column(PIPELINE_RUNS, sa.Column("step_ended_at", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    """Bỏ cột (tab Nhật ký lại chỉ có giờ bắt đầu/kết thúc của cả lượt)."""
    op.drop_column(PIPELINE_RUNS, "step_ended_at")
