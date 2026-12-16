"""회의록 항목 색인과 색인이 따라잡은 승인 버전을 만듭니다 (APP-1462).

행은 승인한 회의의 회의록에만 남은 결정·할 일(프로젝트에 반영하지 않은 것)이고, server 원본에서 언제든 다시
만들 수 있는 파생 데이터입니다. downgrade 로 지워도 원본을 잃지 않고, 다음 승인 사건이 `since=0` 부터 채웁니다.

검색은 늘 노트 id 로 먼저 좁혀서 trgm·벡터 인덱스를 만들지 않습니다(`candidate_index` 가 같은 이유로 0021 에서
지웠습니다). 노트 삭제와 검색이 쓰는 `note_id` 인덱스 하나만 둡니다.

Revision ID: 0033
Revises: 0032
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536


def upgrade() -> None:
    op.create_table(
        "meeting_record_index",
        sa.Column("project_id", sa.String(13), primary_key=True),
        sa.Column("item_id", sa.String(13), primary_key=True),
        sa.Column("note_id", sa.String(13), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("embedding_model", sa.Text(), nullable=True),
    )
    op.create_index("ix_meeting_record_index_note_id", "meeting_record_index", ["note_id"])
    op.create_table(
        "meeting_record_versions",
        sa.Column("project_id", sa.String(13), primary_key=True),
        # 교체가 끝나기 전에는 비어 있습니다. 끝낸 따라잡기만 자기 버전을 적습니다.
        sa.Column("approval_version", sa.BigInteger(), nullable=True),
        sa.Column("replacing_version", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("meeting_record_versions")
    op.drop_index("ix_meeting_record_index_note_id", table_name="meeting_record_index")
    op.drop_table("meeting_record_index")
