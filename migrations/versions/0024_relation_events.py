"""실시간 관계 흐름의 작업 원장을 만듭니다 (APP-775).

회의마다 관계 사건을 순번대로 덧붙이기만 합니다. 최종 관계는 회의 뒤 분석의 RELATIONS 본문으로
server 에 갑니다 — 결정은 `docs/decisions/2026-10-01-relation-ledger-in-ai-db.md`.
칸 이름은 server 시제품(`relation_events`)과 wire 모양을 따릅니다. 판·근거·병합 원래 끝점은
관계를 가르지 않는 사건 내용이라 `payload` 에 둡니다.

원장은 다른 곳에서 다시 만들 수 없어, 행이 있으면 downgrade 를 거부합니다.

Revision ID: 0024
Revises: 0023
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "relation_events",
        sa.Column("note_id", sa.String(13), primary_key=True),
        # 회의 안에서 0 부터 매긴 이력 위치입니다. 덧붙일 때의 읽은 길이가 첫 순번입니다.
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("source_proposal_id", sa.String(13), nullable=False),
        sa.Column("target_proposal_id", sa.String(13), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("actor", sa.String(8), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE relation_events IN ACCESS EXCLUSIVE MODE"))
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM relation_events)")):
        raise RuntimeError("관계 원장에 데이터가 있어 downgrade할 수 없습니다")
    op.drop_table("relation_events")
