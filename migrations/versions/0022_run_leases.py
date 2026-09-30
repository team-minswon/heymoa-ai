"""모델 호출 동안 DB 연결을 쥐지 않도록 분석 실행의 advisory lock 을 행 임대로 바꿉니다 (APP-766).

회의·프로젝트 분석 실행은 만료 시각(`lease_expires_at`)을 둡니다. 잠금은 실행 내내 연결 하나를 쥐었고,
임대는 시작할 때 한 번 적는 짧은 쿼리입니다. 옛 실행 중 행은 비어 있어 끊긴 실행으로 읽힙니다.
실시간 회의의 겹침은 0020 의 열린 시도 유니크 인덱스가 막으므로 칸을 더하지 않습니다.

Revision ID: 0022
Revises: 0021
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUNS = ("meeting_analysis_runs", "project_analysis_runs")


def upgrade() -> None:
    for table in _RUNS:
        op.add_column(
            table, sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    for table in _RUNS:
        op.drop_column(table, "lease_expires_at")
