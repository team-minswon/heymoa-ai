"""실시간 시도 원장을 상태 기계에서 로그로 줄이고, 피드 루프의 소비 상태를 지웁니다.

색인은 cycle 이 서버 스냅숏에서 직접 쓰므로 `live_context_progress` 의 `feed_cursor`·
`feed_stopped` 와 그 부분 색인을 지웁니다. 시도 상태는 `STARTED`·`PROCESSED`·`FAILED` 셋이고, payload·재시도 횟수·재전송 횟수 칸은
지웁니다. 서버 run 이 정본이라 payload 를 다시 보낼 일이 없습니다. 대신 배달 횟수와
시각 칸, 대기 칸으로 옮긴 구간을 다시 들 시각을 둡니다.

옛 행은 `PROCESSED` 를 그대로 두고, 서버에 보냈을 수 있는 `PREPARED`·`UNKNOWN_APPLY_RESULT` 는
`STARTED` 로 둡니다 — 새 앱이 같은 run 으로 서버에 결과를 되물어 닫습니다. 보내기 전 실패
(`RETRYABLE_FAILURE`)와 이미 닫힌 나머지는 `FAILED` 로 접습니다. note 당 열린 시도는 하나라
부분 유일 색인으로 막습니다(옛 원장도 같은 불변식이라 이관에서 둘이 생기지 않습니다). downgrade 는 칸을
되살리되 지운 payload 는 안 돌아옵니다.

관계 판정을 받은 명제를 `live_context_progress.relation_judged` 에 둡니다. 관계 이력(서버)에는
간선이 생긴 명제만 남아, 관계 없음으로 끝난 명제를 다시 묻지 않으려면 따로 기록해야 합니다.

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "live_context_attempts"
_STATUSES = ("STARTED", "PROCESSED", "FAILED")
_OLD_STATUSES = (
    "PREPARED",
    "RETRYABLE_FAILURE",
    "UNKNOWN_APPLY_RESULT",
    "PROCESSED",
    "ABANDONED",
    "STALE",
)
_OLD_UNRESOLVED = ("PREPARED", "RETRYABLE_FAILURE", "UNKNOWN_APPLY_RESULT")


_PROGRESS = "live_context_progress"


def upgrade() -> None:
    # 색인 작업이 끝난 회의의 마지막 명제를 넣고, 임베딩을 cycle 밖에서 채웁니다.
    op.add_column(_PROGRESS, sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(_PROGRESS, sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        _PROGRESS,
        sa.Column(
            "relation_judged",
            postgresql.ARRAY(sa.String(13)),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    # 옛 피드가 아직 다 받지 못한 회의는 색인 작업 대기열로 옮깁니다. 피드 칸을 지우기 전에
    # 해야 합니다 — 지운 뒤에는 어느 회의가 밀렸는지 알 수 없어 마지막 명제가 영영 빠집니다.
    op.execute(
        sa.text(
            "UPDATE live_context_progress SET processed_at = now() "
            "WHERE lane_status = 'ACTIVE' AND NOT feed_stopped"
        )
    )
    op.drop_index("ix_live_context_progress_feed", table_name=_PROGRESS)
    op.drop_column(_PROGRESS, "feed_stopped")
    op.drop_column(_PROGRESS, "feed_cursor")
    op.drop_index("uq_live_context_attempts_unresolved_note", table_name=_TABLE)
    for name in (
        "ck_live_attempt_status",
        "ck_live_attempt_payload_by_status",
        "ck_live_attempt_retry_failure",
        "ck_live_attempt_retry_nonnegative",
        "ck_live_attempt_republish_nonnegative",
    ):
        op.drop_constraint(name, _TABLE, type_="check")
    for column in ("snapshot_key", "payload", "payload_hash", "retry_count", "republish_count"):
        op.drop_column(_TABLE, column)

    op.add_column(
        _TABLE, sa.Column("delivery_count", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(_TABLE, sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(_TABLE, sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(_TABLE, sa.Column("republished_at", sa.DateTime(timezone=True), nullable=True))

    op.execute(
        sa.text(
            "UPDATE live_context_attempts SET status = 'STARTED', failure = NULL "
            "WHERE status IN ('PREPARED', 'UNKNOWN_APPLY_RESULT')"
        )
    )
    op.execute(
        sa.text(
            "UPDATE live_context_attempts SET status = 'FAILED', "
            "failure = COALESCE(failure, 'MIGRATED'), finished_at = now() "
            "WHERE status NOT IN ('PROCESSED', 'STARTED')"
        )
    )
    # 아직 끝까지 처리하지 못한 회의의 실패만 다시 듭니다(사용자 결정). 끝난 회의는 회의 뒤
    # 분석이 이미 돌았으므로 옛 lane 이 포기한 기록으로 둡니다. 손실 0 은 새 lane 부터입니다.
    op.execute(
        sa.text(
            "UPDATE live_context_attempts AS attempt SET next_attempt_at = now() "
            "FROM live_context_progress AS progress "
            "WHERE attempt.note_id = progress.note_id AND attempt.status = 'FAILED' "
            "AND progress.lane_status = 'ACTIVE' AND (progress.boundary_sequence IS NULL "
            "OR progress.watermark_sequence < progress.boundary_sequence)"
        )
    )
    op.execute(
        sa.text(
            "UPDATE live_context_attempts SET finished_at = now() "
            "WHERE status = 'PROCESSED' AND finished_at IS NULL"
        )
    )

    statuses = ", ".join(repr(status) for status in _STATUSES)
    op.create_check_constraint("ck_live_attempt_status", _TABLE, f"status IN ({statuses})")
    op.create_check_constraint("ck_live_attempt_delivery_positive", _TABLE, "delivery_count >= 1")
    op.create_check_constraint(
        "ck_live_attempt_failure_by_status",
        _TABLE,
        "(status = 'FAILED') = (failure IS NOT NULL)",
    )
    op.create_index(
        "ix_live_context_attempts_open",
        _TABLE,
        ["note_id"],
        unique=True,
        postgresql_where=sa.text("status = 'STARTED'"),
    )
    op.create_index(
        "ix_live_context_attempts_waiting",
        _TABLE,
        ["next_attempt_at"],
        postgresql_where=sa.text("status = 'FAILED' AND next_attempt_at IS NOT NULL"),
    )
    op.create_index("ix_live_context_attempts_range", _TABLE, ["note_id", "from_sequence"])
    op.create_index(
        "ix_live_context_progress_unindexed",
        _PROGRESS,
        ["note_id"],
        postgresql_where=sa.text(
            "lane_status = 'ACTIVE' AND processed_at IS NOT NULL "
            "AND (indexed_at IS NULL OR processed_at > indexed_at)"
        ),
    )
    for table in ("candidate_index", "transcript_units"):
        op.create_index(
            f"ix_{table}_embedding_pending",
            table,
            ["note_id"],
            postgresql_where=sa.text("embedding_status = 'PENDING'"),
        )


def downgrade() -> None:
    for table in ("candidate_index", "transcript_units"):
        op.drop_index(f"ix_{table}_embedding_pending", table_name=table)
    op.drop_index("ix_live_context_progress_unindexed", table_name=_PROGRESS)
    op.drop_column(_PROGRESS, "relation_judged")
    op.drop_column(_PROGRESS, "indexed_at")
    op.drop_column(_PROGRESS, "processed_at")
    # 되살린 피드는 커서 없이 처음부터 받고, 끝난 회의는 멈춘 것으로 둡니다(0009 와 같은 채움).
    op.add_column(_PROGRESS, sa.Column("feed_cursor", sa.Text(), nullable=True))
    op.add_column(
        _PROGRESS,
        sa.Column("feed_stopped", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        sa.text(
            "UPDATE live_context_progress SET feed_stopped = true "
            "WHERE boundary_sequence IS NOT NULL AND watermark_sequence >= boundary_sequence"
        )
    )
    op.create_index(
        "ix_live_context_progress_feed",
        _PROGRESS,
        ["note_id"],
        postgresql_where=sa.text("lane_status = 'ACTIVE' AND NOT feed_stopped"),
    )
    for name in (
        "ix_live_context_attempts_range",
        "ix_live_context_attempts_waiting",
        "ix_live_context_attempts_open",
    ):
        op.drop_index(name, table_name=_TABLE)
    for name in (
        "ck_live_attempt_failure_by_status",
        "ck_live_attempt_delivery_positive",
        "ck_live_attempt_status",
    ):
        op.drop_constraint(name, _TABLE, type_="check")
    for column in (
        "republished_at",
        "next_attempt_at",
        "finished_at",
        "started_at",
        "delivery_count",
    ):
        op.drop_column(_TABLE, column)

    op.add_column(_TABLE, sa.Column("snapshot_key", sa.Text(), nullable=True))
    op.add_column(_TABLE, sa.Column("payload", sa.LargeBinary(), nullable=True))
    op.add_column(_TABLE, sa.Column("payload_hash", sa.Text(), nullable=True))
    op.add_column(
        _TABLE, sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        _TABLE, sa.Column("republish_count", sa.Integer(), nullable=False, server_default="0")
    )
    # 옛 앱은 열린 상태에 payload 를 요구하므로 되돌린 행은 전부 닫힌 모양이어야 합니다.
    op.execute(
        sa.text(
            "UPDATE live_context_attempts SET status = 'ABANDONED', "
            "failure = COALESCE(failure, 'MIGRATED') WHERE status <> 'PROCESSED'"
        )
    )
    # 열린 시도를 닫았으니 그 구간을 다시 들게 워터마크를 되돌리지는 않습니다. payload 가 없는
    # 옛 앱이 되물을 수 없어서입니다.
    # 옛 제약은 PROCESSED 에 payload 를 요구합니다. 옛 앱은 payload 를 미해결 시도의 회수에만
    # 읽으므로 처리된 행은 빈 값으로 채웁니다.
    op.execute(
        sa.text(
            "UPDATE live_context_attempts SET payload = ''::bytea "
            "WHERE status = 'PROCESSED' AND payload IS NULL"
        )
    )
    old_statuses = ", ".join(repr(status) for status in _OLD_STATUSES)
    op.create_check_constraint("ck_live_attempt_status", _TABLE, f"status IN ({old_statuses})")
    op.create_check_constraint("ck_live_attempt_retry_nonnegative", _TABLE, "retry_count >= 0")
    op.create_check_constraint(
        "ck_live_attempt_republish_nonnegative", _TABLE, "republish_count >= 0"
    )
    op.create_check_constraint(
        "ck_live_attempt_retry_failure",
        _TABLE,
        "status <> 'RETRYABLE_FAILURE' OR (retry_count > 0 AND failure IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_live_attempt_payload_by_status",
        _TABLE,
        "(status = 'RETRYABLE_FAILURE' AND (payload IS NULL)) OR "
        "(status IN ('PREPARED', 'UNKNOWN_APPLY_RESULT', 'PROCESSED') "
        "AND (payload IS NOT NULL)) OR status IN ('ABANDONED', 'STALE')",
    )
    unresolved = ", ".join(repr(status) for status in _OLD_UNRESOLVED)
    op.create_index(
        "uq_live_context_attempts_unresolved_note",
        _TABLE,
        ["note_id"],
        unique=True,
        postgresql_where=sa.text(f"status IN ({unresolved})"),
    )
