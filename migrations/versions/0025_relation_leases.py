"""실시간 관계 흐름의 회의 임대를 진행 행에 둡니다 (APP-775).

ECS 태스크 둘이 같은 회의의 관계를 같은 주기에 판정하면 한쪽은 이력 충돌로 판정을 버립니다.
판정 전에 짧은 트랜잭션으로 임대를 잡아 한 태스크만 돌립니다. 판정 동안 연결을 쥐지 않으려고
세션 advisory lock 대신 행 임대를 씁니다(APP-766 과 같은 이유).

Revision ID: 0025
Revises: 0024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "live_context_progress", sa.Column("relation_lease_owner", sa.String(13), nullable=True)
    )
    op.add_column(
        "live_context_progress",
        sa.Column("relation_lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("live_context_progress", "relation_lease_expires_at")
    op.drop_column("live_context_progress", "relation_lease_owner")
