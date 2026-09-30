"""쓰이지 않는 검색 인덱스 셋을 지웁니다 (APP-767).

`candidate_index` 는 늘 `note_id` 로 좁힌 뒤 회의 하나를 전수 계산해 trgm GIN·HNSW 를 안 탑니다.
HNSW 는 임베딩을 채울 때마다 그래프를 고치는 값만 치렀습니다(운영 idx_scan 0, 44.7MB).
`transcript_unit_segments` 는 `unit_id` 로만 읽어 `segment_id` 인덱스가 안 쓰입니다.

인덱스만 지워 옛 앱이 그대로 돕니다. downgrade 는 0009·0010 의 정의로 되살립니다.

Revision ID: 0021
Revises: 0020
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_DROPPED = (
    "ix_candidate_index_hnsw",
    "ix_candidate_index_trgm",
    "ix_transcript_unit_segments_segment",
)


def upgrade() -> None:
    # 일반 DROP INDEX 는 표에 ACCESS EXCLUSIVE 를 커밋까지 쥐어, 도는 옛 앱의 1초 폴링을 세우고
    # 노트 삭제(transcript_units → candidate_index 순)와 역순 잠금이 된다. CONCURRENTLY 는
    # 트랜잭션 밖에서만 돌고, 하나씩 따로 커밋되므로 중간에 실패해도 IF EXISTS 로 다시 돌면 된다.
    with op.get_context().autocommit_block():
        for name in _DROPPED:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")


def downgrade() -> None:
    op.execute(
        "CREATE INDEX ix_candidate_index_trgm ON candidate_index USING gin (content gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_candidate_index_hnsw "
        "ON candidate_index USING hnsw (embedding vector_cosine_ops)"
    )
    op.create_index(
        "ix_transcript_unit_segments_segment", "transcript_unit_segments", ["segment_id"]
    )
