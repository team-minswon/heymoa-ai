"""프로젝트 분석의 고정 입력과 단일 목적 결과를 보관합니다."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_analysis_runs",
        sa.Column("request_id", sa.String(13), primary_key=True),
        sa.Column("run_id", sa.String(13), nullable=False, unique=True),
        sa.Column("input_version", sa.String(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("callback_url", sa.String(), nullable=False),
        sa.Column("previous_run_id", sa.String(13), nullable=True),
        sa.Column("snapshot", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("owner", sa.String(13), nullable=True),
        sa.Column("result", JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("project_analysis_runs")
