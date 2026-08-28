"""실시간 Context 진행 상태와 attempt ledger를 추가합니다.

Revision ID: 0008
Revises: 0007

운영 활성화 전까지만 0007로 되돌릴 수 있습니다. **0006까지 내리면 0007의 trigram 색인이
같이 사라져 전사 검색이 순차 검색이 됩니다.** 활성화한 뒤에는 ledger를 보존하고
server reconcile 없이 downgrade하지 않습니다.
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ATTEMPT_STATUSES = (
    "PREPARED",
    "RETRYABLE_FAILURE",
    "UNKNOWN_APPLY_RESULT",
    "PROCESSED",
    "ABANDONED",
    "STALE",
)
_ACTIVE_LANE = "ACTIVE"
"""`LaneStatus.ACTIVE` 입니다. 마이그레이션은 코드 enum 을 import 하지 않습니다 —
지난 판을 되짚을 때 그 enum 이 이미 바뀌어 있을 수 있습니다."""

_UNRESOLVED_STATUSES = (
    "PREPARED",
    "RETRYABLE_FAILURE",
    "UNKNOWN_APPLY_RESULT",
)
_LANE_STATUSES = (
    "ACTIVE",
    "BLOCKED_AUTH",
    "BLOCKED_CONTRACT",
    "STOPPED_NOT_FOUND",
)

_PAYLOAD_NULL = "snapshot_key IS NULL AND payload IS NULL AND payload_hash IS NULL"
_PAYLOAD_PRESENT = "snapshot_key IS NOT NULL AND payload IS NOT NULL AND payload_hash IS NOT NULL"


def upgrade() -> None:
    _create_progress_table()
    _create_attempt_table()
    _create_unresolved_index()
    _create_active_progress_index()


def _create_progress_table() -> None:
    op.create_table(
        "live_context_progress",
        *_progress_columns(),
        *_progress_constraints(),
    )


def _progress_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("note_id", sa.String(13), primary_key=True),
        sa.Column("watermark_sequence", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("boundary_sequence", sa.BigInteger(), nullable=True),
        sa.Column("lane_status", sa.String(32), nullable=False, server_default="ACTIVE"),
        sa.Column("lane_failure", sa.Text(), nullable=True),
    )


def _progress_constraints() -> tuple[sa.CheckConstraint, ...]:
    blocked = ", ".join(repr(status) for status in _LANE_STATUSES[1:])
    return (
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
        sa.CheckConstraint(
            "(lane_status = 'ACTIVE' AND lane_failure IS NULL) OR "
            f"(lane_status IN ({blocked}) "
            "AND lane_failure IS NOT NULL)",
            name="ck_live_progress_lane_state",
        ),
    )


def _create_attempt_table() -> None:
    op.create_table(
        "live_context_attempts",
        *_attempt_columns(),
        *_attempt_constraints(),
    )


def _attempt_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column("run_key", sa.String(13), primary_key=True),
        sa.Column(
            "note_id",
            sa.String(13),
            sa.ForeignKey("live_context_progress.note_id"),
            nullable=False,
        ),
        sa.Column("from_sequence", sa.BigInteger(), nullable=False),
        sa.Column("to_sequence", sa.BigInteger(), nullable=False),
        sa.Column("snapshot_key", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        # payload 를 만든 **뒤**의 재전송입니다. retry_count 와 갈라 둡니다 — 합치면
        # payload 전에 두 번 실패한 attempt 가 첫 재전송에 바로 상한을 칩니다.
        sa.Column("republish_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.LargeBinary(), nullable=True),
        sa.Column("payload_hash", sa.Text(), nullable=True),
        sa.Column("failure", sa.Text(), nullable=True),
    )


def _attempt_constraints() -> tuple[sa.CheckConstraint, ...]:
    statuses = ", ".join(repr(status) for status in _ATTEMPT_STATUSES)
    return (
        sa.CheckConstraint(
            "from_sequence >= 0 AND to_sequence >= from_sequence",
            name="ck_live_attempt_sequence_range",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_live_attempt_retry_nonnegative"),
        sa.CheckConstraint("republish_count >= 0", name="ck_live_attempt_republish_nonnegative"),
        sa.CheckConstraint(
            f"status IN ({statuses})",
            name="ck_live_attempt_status",
        ),
        sa.CheckConstraint(
            f"({_PAYLOAD_NULL}) OR ({_PAYLOAD_PRESENT})",
            name="ck_live_attempt_payload_trio",
        ),
        sa.CheckConstraint(
            f"(status = 'RETRYABLE_FAILURE' AND ({_PAYLOAD_NULL})) OR "
            f"(status IN ('PREPARED', 'UNKNOWN_APPLY_RESULT', 'PROCESSED') "
            f"AND ({_PAYLOAD_PRESENT})) OR status IN ('ABANDONED', 'STALE')",
            name="ck_live_attempt_payload_by_status",
        ),
        sa.CheckConstraint(
            "status <> 'RETRYABLE_FAILURE' OR (retry_count > 0 AND failure IS NOT NULL)",
            name="ck_live_attempt_retry_failure",
        ),
    )


def _create_unresolved_index() -> None:
    unresolved = ", ".join(repr(status) for status in _UNRESOLVED_STATUSES)
    op.create_index(
        "uq_live_context_attempts_unresolved_note",
        "live_context_attempts",
        ["note_id"],
        unique=True,
        postgresql_where=sa.text(f"status IN ({unresolved})"),
    )


def _create_active_progress_index() -> None:
    """1초마다 도는 poll 이 완료된 원장까지 훑지 않게 합니다.

    `live_context_progress` 는 영구 보존이라 끝난 회의가 계속 쌓입니다. 부분 색인이 없으면
    pending 이 몇 건이든 매 poll 이 표 전체를 읽습니다.

    **`lane_status` 만으로는 안 걸러집니다.** 끝난 회의도 `ACTIVE` 로 남아서(완료를 뜻하는
    lane 값이 없습니다) 색인이 영구 원장 전체만큼 커집니다. 조회가 실제로 쓰는 조건까지
    predicate 에 넣어야 남는 것이 "아직 밀린 회의" 뿐이 됩니다.
    """
    op.create_index(
        "ix_live_context_progress_pending",
        "live_context_progress",
        ["note_id"],
        postgresql_where=sa.text(
            f"lane_status = '{_ACTIVE_LANE}' AND "
            "(boundary_sequence IS NULL OR watermark_sequence < boundary_sequence)"
        ),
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
    op.drop_index("ix_live_context_progress_pending", table_name="live_context_progress")
    op.drop_index(
        "uq_live_context_attempts_unresolved_note",
        table_name="live_context_attempts",
    )
    op.drop_table("live_context_attempts")
    op.drop_table("live_context_progress")
