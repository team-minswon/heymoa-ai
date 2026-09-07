"""새 회의 분석의 재현 입력과 영역별 전달 결과를 보관합니다."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "meeting_analysis_runs",
        sa.Column("request_id", sa.String(13), primary_key=True),
        sa.Column("run_id", sa.String(13), nullable=False, unique=True),
        sa.Column("input_version", sa.String(), nullable=False),
        sa.Column("requested", JSONB(), nullable=False),
        sa.Column("callback_url", sa.String(), nullable=False),
        sa.Column("previous_run_id", sa.String(13), nullable=True),
        sa.Column("snapshot", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("owner", sa.String(13), nullable=True),
        sa.Column("results", JSONB(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("meeting_analysis_runs")
