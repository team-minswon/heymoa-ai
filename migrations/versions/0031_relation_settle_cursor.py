"""회의 중 관계 thread 의 주기 커서·기다리는 끝점 변화와, 회의 끝 마무리 시각 칸을 더합니다(APP-924).

기본값이 있어 이 칸을 모르는 이전 앱이 행을 넣어도 깨지지 않습니다. downgrade 로 지워도 이전 앱은 그대로 돕니다.

Revision ID: 0031
Revises: 0030
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agenda_settle_progress",
        sa.Column("relation_settled_batches", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "agenda_settle_progress",
        sa.Column("endpoint_changes", JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column("agenda_settle_progress", sa.Column("closed_at", sa.DateTime(timezone=True)))
    op.add_column("agenda_settle_progress", sa.Column("relation_advance_key", sa.String(13)))


def downgrade() -> None:
    op.drop_column("agenda_settle_progress", "relation_advance_key")
    op.drop_column("agenda_settle_progress", "closed_at")
    op.drop_column("agenda_settle_progress", "endpoint_changes")
    op.drop_column("agenda_settle_progress", "relation_settled_batches")
