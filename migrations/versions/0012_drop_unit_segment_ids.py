"""단위 표의 세그먼트 식별자 배열을 지운다. 정본은 발화 행이다.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "transcript_units"
_COLUMN = "segment_ids"


def upgrade() -> None:
    op.drop_column(_TABLE, _COLUMN)


def downgrade() -> None:
    """발화 행에서 배열을 되살립니다. 0010 뒤 행은 발화를 갖고 있어 값이 그대로 돌아옵니다."""
    op.add_column(_TABLE, sa.Column(_COLUMN, ARRAY(sa.Text()), nullable=False, server_default="{}"))
    op.execute(
        f"""
        UPDATE {_TABLE} AS unit
        SET {_COLUMN} = filled.ids
        FROM (
            SELECT unit_id, array_agg(segment_id::text ORDER BY ordinal) AS ids
            FROM transcript_unit_segments
            GROUP BY unit_id
        ) AS filled
        WHERE filled.unit_id = unit.id
        """  # noqa: S608 — 값은 이 파일의 상수입니다
    )
