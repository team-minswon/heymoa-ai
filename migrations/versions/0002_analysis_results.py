"""분석 결과 보관 (멱등성 캐시)

server가 워치독으로 같은 analysisId를 다시 보낼 때 분석을 처음부터 하지 않기 위한 것이다.
잡의 상태 머신이 아니다 — 그건 heymoa-server가 갖는다.

결과를 jsonb 하나로 두는 이유: 이 테이블은 analysis_id로만 조회하고 항목별로 쿼리할 일이
없다. 컬럼으로 펼쳐두면 항목이 늘 때마다 마이그레이션이 필요해진다.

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
