"""끊긴 회의 분석 실행을 한 번 처음부터 다시 돌렸는지 (APP-751).

큐로 받은 요청은 ai 가 죽으면 메시지가 다시 나타나 다른 태스크가 받습니다. 그때 실행을 처음부터
다시 돌리되 한 번만 돌립니다 — 두 번째로 끊기면 지금처럼 중단으로 종결해 사용자에게 알립니다.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "meeting_analysis_runs",
        sa.Column("restarted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("meeting_analysis_runs", "restarted")
