"""실시간 Context 진행 상태와 attempt ledger를 추가합니다.

Revision ID: 0007
Revises: 0006

운영 활성화 전까지만 0006으로 되돌릴 수 있습니다. 활성화한 뒤에는 ledger를 보존하고
server reconcile 없이 downgrade하지 않습니다.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ATTEMPT_STATUSES = (
    "PREPARED",
    "RETRYABLE_FAILURE",
    "UNKNOWN_APPLY_RESULT",
    "PROCESSED",
    "ABANDONED",
    "STALE",
    "BLOCKED_CONTRACT",
    "BLOCKED_AUTH",
    "STOPPED_NOT_FOUND",
)
_UNRESOLVED_STATUSES = (
    "PREPARED",
    "RETRYABLE_FAILURE",
    "UNKNOWN_APPLY_RESULT",
    "BLOCKED_CONTRACT",
    "BLOCKED_AUTH",
    "STOPPED_NOT_FOUND",
)


def upgrade() -> None:
    op.create_table(
        "live_context_progress",
        sa.Column("note_id", sa.String(13), primary_key=True),
        sa.Column("watermark_sequence", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("boundary_sequence", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "watermark_sequence >= 0", name="ck_live_progress_watermark_nonnegative"
        ),
        sa.CheckConstraint(
            "boundary_sequence IS NULL OR boundary_sequence >= 0",
            name="ck_live_progress_boundary_nonnegative",
        ),
        sa.CheckConstraint(
            "boundary_sequence IS NULL OR watermark_sequence <= boundary_sequence",
            name="ck_live_progress_watermark_within_boundary",
        ),
    )
    op.create_table(
        "live_context_attempts",
        sa.Column("run_key", sa.String(13), primary_key=True),
        sa.Column(
            "note_id",
            sa.String(13),
            sa.ForeignKey("live_context_progress.note_id"),
            nullable=False,
        ),
        sa.Column("from_sequence", sa.BigInteger(), nullable=False),
        sa.Column("to_sequence", sa.BigInteger(), nullable=False),
        sa.Column("snapshot_key", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("payload", sa.LargeBinary(), nullable=False),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        sa.Column("failure", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "from_sequence >= 0 AND to_sequence >= from_sequence",
            name="ck_live_attempt_sequence_range",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_live_attempt_retry_nonnegative"),
        sa.CheckConstraint(
            f"status IN ({', '.join(repr(status) for status in _ATTEMPT_STATUSES)})",
            name="ck_live_attempt_status",
        ),
    )
    unresolved = ", ".join(repr(status) for status in _UNRESOLVED_STATUSES)
    op.create_index(
        "uq_live_context_attempts_unresolved_note",
        "live_context_attempts",
        ["note_id"],
        unique=True,
        postgresql_where=sa.text(f"status IN ({unresolved})"),
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("LOCK TABLE live_context_attempts, live_context_progress IN ACCESS EXCLUSIVE MODE")
    )
    has_ledger = connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM live_context_progress) "
            "OR EXISTS (SELECT 1 FROM live_context_attempts)"
        )
    )
    if has_ledger:
        raise RuntimeError("ledger에 데이터가 있어 downgrade할 수 없습니다")
    op.drop_index(
        "uq_live_context_attempts_unresolved_note",
        table_name="live_context_attempts",
    )
    op.drop_table("live_context_attempts")
    op.drop_table("live_context_progress")
