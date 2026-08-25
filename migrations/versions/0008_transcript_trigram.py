"""전사 조각의 trigram 색인 (pg_trgm)

벡터와 같은 행을 읽는다. 조각을 두 벌 쌓지 않으려고 `transcript_embeddings.text`에
GIN을 얹는다.

`%` 연산자가 GIN을 타고, 문턱은 `pg_trgm.similarity_threshold`로 세션에 건다.
`WHERE similarity(...) >= 문턱`으로 쓰면 전수 계산이라 질의당 5초다.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transcript_embeddings_trgm "
        "ON transcript_embeddings USING gin (text gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transcript_embeddings_trgm")
