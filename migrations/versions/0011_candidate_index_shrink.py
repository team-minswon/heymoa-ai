"""후보 색인에서 스냅샷이 실어 오는 칸을 걷고 임베딩 출처를 남긴다.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "candidate_index"

_EMBEDDING_STATUSES = ("PENDING", "EMBEDDED", "ABANDONED")
_ABANDONED_KEY = "embedding_abandoned"
_CANDIDATE_STATUSES = ("OPEN", "CLOSED")


def _derived_columns() -> tuple[sa.Column[Any], ...]:
    """스냅샷이 매 주기 실어 오는 사본입니다.

    되돌릴 때 값이 아니라 **모양만** 복구합니다 — 후보의 정본은 server 이고 이 표는
    파생이라, 다음 피드 페이지가 채웁니다.
    """
    return (
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column("kind", sa.String(16), nullable=False, server_default="FACT"),
        sa.Column("status", sa.String(8), nullable=False, server_default="OPEN"),
        sa.Column("close_reason", sa.String(16), nullable=True),
        sa.Column(
            "evidence_sequences", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"
        ),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("metadata", JSONB(), nullable=False, server_default="{}"),
    )


def _derived_constraints() -> tuple[tuple[str, str], ...]:
    """0009 가 사본 칸에 걸었던 제약입니다. 칸과 같이 사라지고 같이 돌아옵니다."""
    statuses = ", ".join(repr(status) for status in _CANDIDATE_STATUSES)
    return (
        (f"ck_{_TABLE}_status", f"status IN ({statuses})"),
        (f"ck_{_TABLE}_revision", "revision >= 1"),
    )


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("embedding_model", sa.Text(), nullable=True))
    op.add_column(
        _TABLE,
        sa.Column("embedding_status", sa.Text(), nullable=False, server_default="PENDING"),
    )
    op.execute(
        f"""
        UPDATE {_TABLE}
        SET embedding_status =
            CASE WHEN embedding IS NOT NULL THEN 'EMBEDDED'
                 WHEN metadata ? '{_ABANDONED_KEY}' THEN 'ABANDONED'
                 ELSE 'PENDING' END
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
    statuses = ", ".join(repr(status) for status in _EMBEDDING_STATUSES)
    op.create_check_constraint(
        f"ck_{_TABLE}_embedding_status", _TABLE, f"embedding_status IN ({statuses})"
    )
    for name, _ in _derived_constraints():
        op.drop_constraint(name, _TABLE)
    for column in _derived_columns():
        op.drop_column(_TABLE, column.name)


def downgrade() -> None:
    for column in _derived_columns():
        op.add_column(_TABLE, column)
    for name, condition in _derived_constraints():
        op.create_check_constraint(name, _TABLE, condition)
    op.drop_constraint(f"ck_{_TABLE}_embedding_status", _TABLE)
    op.execute(
        f"""
        UPDATE {_TABLE}
        SET metadata = jsonb_build_object('{_ABANDONED_KEY}', 'provider_rejected')
        WHERE embedding_status = 'ABANDONED'
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
    op.drop_column(_TABLE, "embedding_status")
    op.drop_column(_TABLE, "embedding_model")
