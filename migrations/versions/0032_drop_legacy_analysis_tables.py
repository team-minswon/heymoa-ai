"""읽고 쓰는 코드가 없는 옛 분석 테이블 둘을 지웁니다 (APP-1425).

`analysis_results` 는 지운 3섹션 분석 lane 의 멱등성 캐시(APP-569), `project_analysis_runs` 는 걷어낸
프로젝트 분석 lane 의 실행 기록(APP-827)입니다. 두 lane 을 지운 앱이 이미 운영에 있어 되돌린 앱도 읽지 않습니다.

**downgrade 는 빈 테이블만 되살립니다. 지운 행은 복구하지 못합니다.**

Revision ID: 0032
Revises: 0031
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("analysis_results")
    op.drop_table("project_analysis_runs")


def downgrade() -> None:
    op.create_table(
        "analysis_results",
        sa.Column("analysis_id", sa.String(32), primary_key=True),
        sa.Column("overview", sa.Text(), nullable=False),
        sa.Column("action_items", sa.Text(), nullable=False),
        sa.Column("insights", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("sections", JSONB(), nullable=False, server_default="{}"),
    )
    op.create_table(
        "project_analysis_runs",
        sa.Column("request_id", sa.String(13), primary_key=True),
        sa.Column("run_id", sa.String(13), nullable=False, unique=True),
        sa.Column("input_version", sa.String(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("callback_url", sa.String(), nullable=False),
        sa.Column("snapshot", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("owner", sa.String(13), nullable=True),
        sa.Column("result", JSONB(none_as_null=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("restarted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
