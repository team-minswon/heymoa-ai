"""server 가 지운 노트의 표식입니다 (APP-711).

표식이 있으면 그 노트의 404 는 경보가 아니고, 뒤늦게 되살아난 행을 다시 지웁니다.
분석 실행에 접수 시각을 더합니다. 안전망이 최근 접수만 훑게 합니다 — 스냅샷이 커서 전체를
주기마다 풀어 보면 안 됩니다. 이미 있는 행은 이 마이그레이션 시각을 받습니다.

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deleted_notes",
        sa.Column("note_id", sa.String(13), primary_key=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "meeting_analysis_runs",
        sa.Column(
            "accepted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_meeting_analysis_runs_accepted_at", "meeting_analysis_runs", ["accepted_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_meeting_analysis_runs_accepted_at", "meeting_analysis_runs")
    op.drop_column("meeting_analysis_runs", "accepted_at")
    op.drop_table("deleted_notes")
