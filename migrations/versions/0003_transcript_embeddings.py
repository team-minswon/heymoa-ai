"""전사 임베딩 (pgvector)

파생 데이터다. 통째로 날아가도 heymoa-server의 전사로 재분석하면 다시 만들어진다.

HNSW 인덱스를 지금 만드는 이유는 테이블이 비어 있어서다 — 데이터가 쌓인 뒤에 만들면
빌드 동안 락이 걸린다. `CREATE EXTENSION vector`는 0001에 이미 있다.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536
"""text-embedding-3-small의 차원이다. 설정으로 빼지 않는다 — 바꾸면 이 파일도 바뀐다."""


def upgrade() -> None:
    op.create_table(
        "transcript_embeddings",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("note_id", sa.String(32), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_ms", sa.BigInteger(), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        # 재적재는 note_id DELETE 후 INSERT다. DELETE가 빠진 경로가 생기면
        # 조용히 중복되는 대신 여기서 터지게 한다.
        sa.UniqueConstraint("note_id", "chunk_index", name="uq_transcript_embeddings_note_chunk"),
    )
    # 워크스페이스 경계를 note_id IN (…)으로 걸기 때문에 이 인덱스가 먼저 탄다.
    op.create_index("ix_transcript_embeddings_note_id", "transcript_embeddings", ["note_id"])
    op.execute(
        "CREATE INDEX ix_transcript_embeddings_hnsw "
        "ON transcript_embeddings USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_table("transcript_embeddings")
