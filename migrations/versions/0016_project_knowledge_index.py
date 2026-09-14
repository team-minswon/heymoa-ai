"""프로젝트 지식 색인과 색인이 따라잡은 승인 버전을 만듭니다.

행은 프로젝트의 현재 지식 노드와 할 일이고 서버 원본에서 언제든 다시 만들 수 있는 파생
데이터입니다. downgrade 로 지워도 원본을 잃지 않고, 다음 회의 분석이 다시 채웁니다.

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536


def upgrade() -> None:
    op.create_table(
        "project_knowledge_index",
        sa.Column("project_id", sa.String(13), primary_key=True),
        sa.Column("item_id", sa.String(13), primary_key=True),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("task_status", sa.String(16), nullable=True),
        # 담당은 사람(USER·GUEST: 계정·임시 참여자 id, 이름) 또는 회의 라벨(SPEAKER_LABEL: 회의 id, 라벨)입니다.
        sa.Column("assignee_type", sa.String(16), nullable=True),
        sa.Column("assignee_ref", sa.String(13), nullable=True),
        sa.Column("assignee_name", sa.Text(), nullable=True),
        sa.Column("due", sa.Date(), nullable=True),
        sa.Column("evidence", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("embedding_model", sa.Text(), nullable=True),
    )
    op.create_table(
        "project_knowledge_versions",
        sa.Column("project_id", sa.String(13), primary_key=True),
        # 교체가 끝나기 전에는 비어 있습니다. 끝낸 교체만 자기 버전을 적습니다.
        sa.Column("approval_version", sa.BigInteger(), nullable=True),
        sa.Column("replacing_version", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("project_knowledge_versions")
    op.drop_table("project_knowledge_index")
