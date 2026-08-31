"""`transcript_embeddings` 를 지웁니다.

0009 가 행을 `transcript_units` 로 복사했고, 쓰는 쪽과 읽는 쪽이 모두 새 표로 옮겨간
것을 확인한 뒤입니다.

**여기만 못 되돌립니다.** downgrade 가 빈 표를 다시 만들지만 행은 안 돌아옵니다 —
정본이 heymoa-server 의 전사라 재분석으로 다시 만드는 것이 복구 경로입니다.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536


def upgrade() -> None:
    op.drop_table("transcript_embeddings")


def downgrade() -> None:
    """빈 표만 되돌립니다. **행은 안 돌아옵니다.**

    되돌린 앱이 없는 표를 읽고 죽는 것만 막습니다. 그 앱의 검색은 빈 결과를 냅니다 —
    옛 앱을 되살릴 일이 있으면 재분석으로 색인을 다시 채웁니다.
    """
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
        sa.UniqueConstraint("note_id", "chunk_index", name="uq_transcript_embeddings_note_chunk"),
    )
    op.create_index("ix_transcript_embeddings_note_id", "transcript_embeddings", ["note_id"])
    op.execute(
        "CREATE INDEX ix_transcript_embeddings_hnsw "
        "ON transcript_embeddings USING hnsw (embedding vector_cosine_ops)"
    )
    op.execute(
        "CREATE INDEX ix_transcript_embeddings_trgm "
        "ON transcript_embeddings USING gin (text gin_trgm_ops)"
    )
