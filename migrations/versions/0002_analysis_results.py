"""분석 결과 보관 (멱등성 캐시)

analysis_id로만 조회하고 항목별로 쿼리할 일이 없어서 jsonb 하나로 둔다.
컬럼으로 펼치면 항목이 늘 때마다 마이그레이션이 필요해진다.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_results",
        sa.Column("analysis_id", sa.String(32), primary_key=True),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("analysis_results")
