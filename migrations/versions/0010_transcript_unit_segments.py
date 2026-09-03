"""전사 세그먼트 표 신설과 단위 컬럼 승격.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNITS = "transcript_units"
_SEGMENTS = "transcript_unit_segments"

_TSID_WIDTH = 13

_EMBEDDING_STATUSES = ("PENDING", "EMBEDDED", "ABANDONED")
_ABANDONED_KEY = "embedding_abandoned"
_ABANDONED_REASON = "provider_rejected"


def upgrade() -> None:
    _create_unit_segments()
    _promote_unit_columns()


def downgrade() -> None:
    _demote_unit_columns()
    op.drop_table(_SEGMENTS)


def _create_unit_segments() -> None:
    op.create_table(
        _SEGMENTS,
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "unit_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{_UNITS}.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("segment_id", sa.String(_TSID_WIDTH), nullable=False),
        # 분석 lane 의 전사에는 sequence 가 없습니다. 그 lane 의 행은 이 칸이 빕니다.
        sa.Column("sequence", sa.BigInteger(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_ms", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("unit_id", "ordinal", name="uq_transcript_unit_segments_ordinal"),
        sa.CheckConstraint("ordinal >= 1", name="ck_transcript_unit_segments_ordinal"),
        sa.CheckConstraint(
            "sequence IS NULL OR sequence >= 1", name="ck_transcript_unit_segments_sequence"
        ),
    )
    # 선별을 통과한 후보의 근거를 식별자로 되짚는 자리입니다.
    op.create_index("ix_transcript_unit_segments_segment", _SEGMENTS, ["segment_id"])


def _promote_unit_columns() -> None:
    op.alter_column(_UNITS, "note_id", type_=sa.String(_TSID_WIDTH), existing_nullable=False)
    op.add_column(_UNITS, sa.Column("start_ms", sa.BigInteger(), nullable=True))
    op.add_column(_UNITS, sa.Column("run_key", sa.String(_TSID_WIDTH), nullable=True))
    _add_embedding_columns(_UNITS)
    op.execute(
        f"""
        UPDATE {_UNITS}
        SET start_ms = CAST(metadata->>'start_ms' AS bigint),
            run_key = metadata->>'run_key',
            embedding_status = {_status_expression()}
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
    _add_embedding_constraints(_UNITS)


def _demote_unit_columns() -> None:
    """승격한 값을 metadata 로 되돌립니다. 이 버전이 만든 행은 컬럼에만 값이 있습니다."""
    op.execute(
        f"""
        UPDATE {_UNITS}
        SET metadata = metadata
            || jsonb_strip_nulls(jsonb_build_object('start_ms', start_ms, 'run_key', run_key))
            || CASE WHEN embedding_status <> 'ABANDONED' THEN '{{}}'::jsonb
                    ELSE jsonb_build_object(
                        '{_ABANDONED_KEY}', '{_ABANDONED_REASON}') END
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
    _drop_embedding_columns(_UNITS)
    op.drop_column(_UNITS, "run_key")
    op.drop_column(_UNITS, "start_ms")
    op.alter_column(_UNITS, "note_id", type_=sa.String(32), existing_nullable=False)


def _add_embedding_columns(table: str) -> None:
    op.add_column(table, sa.Column("embedding_model", sa.Text(), nullable=True))
    op.add_column(
        table,
        sa.Column("embedding_status", sa.Text(), nullable=False, server_default="PENDING"),
    )


def _add_embedding_constraints(table: str) -> None:
    statuses = ", ".join(repr(status) for status in _EMBEDDING_STATUSES)
    op.create_check_constraint(
        f"ck_{table}_embedding_status", table, f"embedding_status IN ({statuses})"
    )


def _drop_embedding_columns(table: str) -> None:
    op.drop_constraint(f"ck_{table}_embedding_status", table)
    op.drop_column(table, "embedding_status")
    op.drop_column(table, "embedding_model")


def _status_expression() -> str:
    # 벡터가 있으면 그것이 먼저입니다. 포기 표식이 남은 채 채워진 행도 EMBEDDED 입니다.
    return (
        "CASE WHEN embedding IS NOT NULL THEN 'EMBEDDED'"
        f" WHEN metadata ? '{_ABANDONED_KEY}' THEN 'ABANDONED' ELSE 'PENDING' END"
    )
