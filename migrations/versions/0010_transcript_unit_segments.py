"""발화를 행으로 남기고 파생 색인의 칸을 정리합니다.

덩어리 본문과 세그먼트 식별자를 배열 둘로 나눠 두면 둘을 다시 짝지을 방법이 없습니다.
이어 붙인 문자로 되쪼개는 것은 "발화 본문에 그 문자가 없다"는, 아무것도 강제하지 않는
가정 위에 섭니다. 그래서 발화를 행으로 내립니다.

나머지는 승격과 삭제입니다. 질의가 매번 캐스팅하던 `metadata` 키는 컬럼이 되고,
**`metadata` 의 키는 안 지웁니다** — 읽는 쪽이 컬럼으로 옮겨가기 전까지 옛 행의 시각이
0 으로 나오면 안 됩니다. 지우는 것은 읽는 쪽이 옮겨간 뒤의 마이그레이션입니다.
읽는 곳이 없거나 스냅샷이 매 주기 실어 오는 후보 색인의 칸은 사라집니다. 후보 색인은
여기서 안 건드립니다 — 칸을 지우면 질의가 없어진 칸을 읽어 그 사이가 깨집니다.
줄이는 것과 질의를 옮기는 것을 같은 단계에서 합니다.

되돌려도 벡터와 본문은 그대로 남습니다. 임베딩을 다시 사지 않습니다.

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
"""계약의 식별자 폭입니다. 네 표가 같은 값을 씁니다."""

_EMBEDDING_STATUSES = ("PENDING", "EMBEDDED", "ABANDONED")
_ABANDONED_KEY = "embedding_abandoned"
_ABANDONED_REASON = "provider_rejected"
"""옛 표식이 담던 유일한 값입니다. 되돌릴 때 이 값으로 씁니다."""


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
    # 선별을 통과한 후보의 근거를 식별자로 되짚습니다. 비어 있을 때 만듭니다 — 쌓인
    # 뒤에 만들면 빌드 동안 락이 걸립니다.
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
    op.execute(
        f"""
        UPDATE {_UNITS}
        SET metadata = metadata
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
    """어느 모델로 만든 벡터인지, 아직 없는 이유가 무엇인지를 행에서 읽게 합니다.

    모델을 바꿀 때 무엇을 다시 사야 하는지가 행에 없으면 표 전체를 다시 삽니다.
    """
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
    # 벡터의 유무와 상태가 갈리면 채울 것이 남았는지를 두 자리가 다르게 답합니다.
    op.create_check_constraint(
        f"ck_{table}_embedded",
        table,
        "(embedding_status = 'EMBEDDED') = (embedding IS NOT NULL)",
    )


def _drop_embedding_columns(table: str) -> None:
    op.drop_constraint(f"ck_{table}_embedded", table)
    op.drop_constraint(f"ck_{table}_embedding_status", table)
    op.drop_column(table, "embedding_status")
    op.drop_column(table, "embedding_model")


def _status_expression() -> str:
    # 벡터가 있으면 그것이 먼저입니다. 포기 표식이 남은 채 채워진 행이 있어도 아래
    # 제약과 어긋나지 않습니다.
    return (
        "CASE WHEN embedding IS NOT NULL THEN 'EMBEDDED'"
        f" WHEN metadata ? '{_ABANDONED_KEY}' THEN 'ABANDONED' ELSE 'PENDING' END"
    )
