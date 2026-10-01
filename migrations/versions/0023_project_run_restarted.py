"""끊긴 프로젝트 분석 실행을 한 번 처음부터 다시 돌렸는지 (APP-786).

프로젝트 분석 요청도 큐로 받습니다. ai 가 죽으면 메시지가 다시 나타나 다른 태스크가 받고, 그때 실행을
처음부터 다시 돌리되 한 번만 돌립니다 — 두 번째로 끊기면 중단으로 종결해 사용자에게 알립니다.
회의 분석의 0019 와 같은 규칙입니다.

Revision ID: 0023
Revises: 0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "project_analysis_runs",
        sa.Column("restarted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("project_analysis_runs", "restarted")
