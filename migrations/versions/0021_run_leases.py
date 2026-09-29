"""모델 호출 동안 DB 연결을 쥐지 않도록 advisory lock 을 행 임대로 바꿉니다 (APP-766).

실시간 회의는 진행 행에 임대 주인과 만료 시각(`lease_owner`·`lease_until`)을, 회의·프로젝트 분석 실행은
만료 시각(`lease_expires_at`)을 둡니다. 잠금은 실행 내내 연결 하나를 쥐었고, 임대는 잡을 때와 놓을 때
짧은 쿼리 하나씩입니다. 옛 실행 중 행은 비어 있어 끊긴 실행으로 읽힙니다.

Revision ID: 0021
Revises: 0020
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUNS = ("meeting_analysis_runs", "project_analysis_runs")


def upgrade() -> None:
    op.add_column("live_context_progress", sa.Column("lease_owner", sa.Text(), nullable=True))
    op.add_column(
        "live_context_progress",
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
    )
    for table in _RUNS:
        op.add_column(
            table, sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    for table in _RUNS:
        op.drop_column(table, "lease_expires_at")
    op.drop_column("live_context_progress", "lease_until")
    op.drop_column("live_context_progress", "lease_owner")
