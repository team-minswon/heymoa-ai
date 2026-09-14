"""회의·프로젝트 분석 실행에서 이전 실행 참조를 지웁니다.

부분 재생성을 계약에서 뺐습니다. downgrade 는 빈 컬럼만 되살리고 지운 값은 되돌리지 않습니다.

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("meeting_analysis_runs", "project_analysis_runs")


def upgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "previous_run_id")


def downgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("previous_run_id", sa.String(13), nullable=True))
