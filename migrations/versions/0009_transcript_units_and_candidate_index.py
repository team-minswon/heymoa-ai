"""표준 단위 색인과 후보 색인을 만들고 옛 chunk 를 이관합니다.

전사에서 파생한 단위(live 의 배치, 분석 lane 의 chunk)가 한 표에 삽니다. 질의 축 —
임베딩·trgm 대상 text·sequence 범위·kind — 만 정식 컬럼이고 나머지 속성은 `metadata`
jsonb 로 받습니다. 속성이 늘 때마다 마이그레이션이 되지 않게 하려는 것입니다.

`transcript_embeddings` 는 여기서 지우지 않습니다. **파괴적 마이그레이션은 앱 배포와
분리합니다** (`deploy/README.md`) — 이 판이 운영에 올라간 것을 확인한 다음 배포의
후속 마이그레이션이 지웁니다.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536
_ACTIVE_LANE = "ACTIVE"
"""`LaneStatus.ACTIVE` 입니다. 마이그레이션은 코드 enum 을 import 하지 않습니다."""
_UNIT_KINDS = ("BATCH", "CHUNK")
_CANDIDATE_STATUSES = ("OPEN", "CLOSED")


def upgrade() -> None:
    _create_transcript_units()
    _create_candidate_index()
    _add_feed_progress()
    _copy_legacy_chunks()


def _add_feed_progress() -> None:
    """피드 소비 상태를 progress 옆에 답니다.

    `feed_stopped` 는 **끝까지 받아낸 뒤에야** 참이 됩니다. dispatch 의 진행 조건으로
    거르면 마지막 apply 가 만든 operation 을 못 받습니다.
    """
    op.add_column("live_context_progress", sa.Column("feed_cursor", sa.Text(), nullable=True))
    op.add_column(
        "live_context_progress",
        sa.Column("feed_stopped", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # **기본값 false 를 옛 행에 그대로 두면 안 됩니다.** 운영 DB 에는 끝난 회의가 쌓여
    # 있어서, 업그레이드하는 순간 전 회의 백필과 임베딩 재구매가 한꺼번에 터집니다.
    # 소비자(shortlist)가 없는 회의는 처음부터 정지 상태로 세웁니다.
    op.execute(
        f"""
        UPDATE live_context_progress
        SET feed_stopped = true
        WHERE lane_status <> '{_ACTIVE_LANE}'
           OR (boundary_sequence IS NOT NULL AND watermark_sequence >= boundary_sequence)
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
    # 영구 원장이라 거를 것이 색인에 없으면 매 주기가 끝난 회의 전부를 훑습니다.
    op.create_index(
        "ix_live_context_progress_feed",
        "live_context_progress",
        ["note_id"],
        postgresql_where=sa.text(f"lane_status = '{_ACTIVE_LANE}' AND NOT feed_stopped"),
    )


def _create_transcript_units() -> None:
    op.create_table("transcript_units", *_unit_columns(), *_unit_constraints())
    op.create_index("ix_transcript_units_note", "transcript_units", ["note_id", "kind"])
    op.create_index(
        "ix_transcript_units_range",
        "transcript_units",
        ["note_id", "from_sequence", "to_sequence"],
        postgresql_where=sa.text("from_sequence IS NOT NULL"),
    )
    # 같은 구간을 두 번 적용해도 행이 한 벌입니다. apply 재전송이 실제로 그 경로입니다.
    op.create_index(
        "uq_transcript_units_batch_range",
        "transcript_units",
        ["note_id", "from_sequence", "to_sequence"],
        unique=True,
        postgresql_where=sa.text("kind = 'BATCH'"),
    )
    op.execute(
        "CREATE INDEX ix_transcript_units_trgm ON transcript_units USING gin (text gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_transcript_units_hnsw "
        "ON transcript_units USING hnsw (embedding vector_cosine_ops)"
    )


def _unit_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("note_id", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("segment_ids", ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("from_sequence", sa.BigInteger(), nullable=True),
        sa.Column("to_sequence", sa.BigInteger(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        # 임베딩은 행보다 늦게 옵니다. 그동안 표면형·식별자 두 축이 그 행을 씁니다.
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("candidate_ids", ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("metadata", JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def _unit_constraints() -> tuple[sa.CheckConstraint, ...]:
    kinds = ", ".join(repr(kind) for kind in _UNIT_KINDS)
    return (
        sa.CheckConstraint(f"kind IN ({kinds})", name="ck_transcript_units_kind"),
        sa.CheckConstraint(
            "(from_sequence IS NULL AND to_sequence IS NULL) OR "
            "(from_sequence >= 1 AND to_sequence >= from_sequence)",
            name="ck_transcript_units_range",
        ),
    )


def _create_candidate_index() -> None:
    op.create_table("candidate_index", *_candidate_columns(), *_candidate_constraints())
    op.create_index("ix_candidate_index_note", "candidate_index", ["note_id"])
    op.execute(
        "CREATE INDEX ix_candidate_index_trgm ON candidate_index USING gin (content gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_candidate_index_hnsw "
        "ON candidate_index USING hnsw (embedding vector_cosine_ops)"
    )


def _candidate_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("candidate_id", sa.String(13), primary_key=True),
        sa.Column("note_id", sa.String(13), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("close_reason", sa.String(16), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_sequence", sa.BigInteger(), nullable=False),
        # 식별자 축의 질의 대상입니다. evidence 상세는 jsonb 에 있지만 sequence 만 빼서
        # 정식 컬럼으로 둡니다 — jsonb 경로로는 질의를 못 겁니다.
        #
        # **GIN 을 안 겁니다.** 이 축은 `max(unnest(...))` 로 순위를 내는 랭킹 축이라
        # 색인이 도울 수 있는 모양이 아니고, 겹침(`&&`) 이진 판정으로 바꾸면 순위가
        # 사라집니다. 겹침 질의가 생기면 그때 겁니다.
        sa.Column(
            "evidence_sequences", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"
        ),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("metadata", JSONB(), nullable=False, server_default="{}"),
    )


def _candidate_constraints() -> tuple[sa.CheckConstraint, ...]:
    statuses = ", ".join(repr(status) for status in _CANDIDATE_STATUSES)
    return (
        sa.CheckConstraint(f"status IN ({statuses})", name="ck_candidate_index_status"),
        sa.CheckConstraint("revision >= 1", name="ck_candidate_index_revision"),
        sa.CheckConstraint("created_sequence >= 1", name="ck_candidate_index_created_sequence"),
    )


def _copy_legacy_chunks() -> None:
    """옛 chunk 를 그대로 옮깁니다. **segment 연결은 새 행부터입니다.**

    옛 행에는 chunk_index 와 start_ms 밖에 없어 segment 로 되짚을 수 없습니다. 검색
    연속성만 지키고 빈 `segment_ids` 로 둡니다.

    **`legacy` 표식을 답니다.** 옛 앱이 그 회의를 통째로 지웠을 때 새 표에 남은 복사본을
    걷어내려면, 새 앱이 자른 조각과 구분되는 자리가 있어야 합니다.

    **여기까지가 이 시점의 스냅샷입니다.** 복사가 끝난 뒤에도 기존 컨테이너는 교체될
    때까지 옛 표에 계속 쓰고, 그 델타는 새 앱이 기동할 때 따라잡습니다
    (`persistence/search/legacy.py`). 그쪽과 SQL 을 공유하지 않습니다 — 마이그레이션은
    그 revision 시점의 모양으로 얼어 있어야 하고, 앱 코드는 계속 바뀝니다.
    """
    op.execute(
        """
        INSERT INTO transcript_units (note_id, kind, text, embedding, metadata)
        SELECT legacy.note_id, 'CHUNK', legacy.text, legacy.embedding,
               jsonb_build_object('chunk_index', legacy.chunk_index,
                                  'start_ms', legacy.start_ms,
                                  'legacy', true)
        FROM transcript_embeddings AS legacy
        WHERE NOT EXISTS (
            SELECT 1 FROM transcript_units AS unit
            WHERE unit.note_id = legacy.note_id AND unit.kind = 'CHUNK'
              AND unit.metadata->>'chunk_index' = legacy.chunk_index::text
        )
        """
    )


def downgrade() -> None:
    op.drop_index("ix_live_context_progress_feed", table_name="live_context_progress")
    op.drop_column("live_context_progress", "feed_stopped")
    op.drop_column("live_context_progress", "feed_cursor")
    op.drop_table("candidate_index")
    op.drop_table("transcript_units")
