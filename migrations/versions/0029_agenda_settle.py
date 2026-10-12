"""안건 확정의 두 표를 더합니다(APP-1054): 안건 제목 색인과 회의 중 확정 진행.

둘 다 server 의 안건 행에서 다시 만들 수 있는 파생입니다. 기존 표는 건드리지 않아 downgrade 로
지우면 그대로 돌아갑니다.

Revision ID: 0029
Revises: 0028
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSIONS = 1536


def upgrade() -> None:
    op.create_table(
        "agenda_index",
        sa.Column("agenda_id", sa.String(13), primary_key=True),
        sa.Column("note_id", sa.String(13), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column("embedding_model", sa.Text(), nullable=True),
    )
    op.create_index("ix_agenda_index_note_id", "agenda_index", ["note_id"])
    op.execute(
        "CREATE INDEX ix_agenda_index_hnsw ON agenda_index USING hnsw (embedding vector_cosine_ops)"
    )
    op.create_table(
        "agenda_settle_progress",
        sa.Column("note_id", sa.String(13), primary_key=True),
        sa.Column("settled_batches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(13), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("indexed_sequence", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("agenda_settle_progress")
    op.drop_index("ix_agenda_index_hnsw", table_name="agenda_index")
    op.drop_index("ix_agenda_index_note_id", table_name="agenda_index")
    op.drop_table("agenda_index")
