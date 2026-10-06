"""관계 판정을 기다리는 회의를 진행 행에 표시합니다 (APP-922).

폴링이 회의마다 색인 전체를 판정 기록과 맞대면 끝난 회의가 쌓일수록 느려집니다. 색인에 열린 명제가
들어오면 표시 번호를 올리고, 다 판정했으면 그 번호까지 지웠다고 적습니다. 번호를 쓰는 까닭은 지우는
쪽이 읽은 뒤 다시 표시된 것을 잃지 않게 하려는 것입니다 — 행 잠금 아래의 증가는 뒤로 가지 않습니다.

이미 끝난 회의(`boundary_sequence` 가 있는)는 표시하지 않습니다. 배포할 때 지난 회의를 소급 판정하지
않습니다(사용자 결정).

같은 배포에서 서버가 끝을 알리지 않은 채 전사가 멈춘 회의를 `STOPPED_IDLE` lane 으로 내립니다. 처리한 적
없는 회의도 멈춘 시간을 재려고 진행 행에 `created_at` 을 둡니다. 있던 행은 배포 시각부터 잽니다.

칼럼 셋 · 제약 다시 걸기 · 색인이 진행 표를 잠급니다. 배포 관문(진행 중인 실시간 회의 0)에서 돌려 그 잠금을 받습니다.

Revision ID: 0028
Revises: 0027
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_live_context_progress_relation_pending"
_LANE_STATE = "ck_live_progress_lane_state"


def _lane_state(stopped: tuple[str, ...]) -> str:
    """0008 의 lane 제약과 같은 모양입니다. ACTIVE 만 실패 원인이 없습니다."""
    listed = ", ".join(repr(status) for status in stopped)
    return (
        "(lane_status = 'ACTIVE' AND lane_failure IS NULL) OR "
        f"(lane_status IN ({listed}) AND lane_failure IS NOT NULL)"
    )


_STOPPED = ("BLOCKED_AUTH", "BLOCKED_CONTRACT", "STOPPED_NOT_FOUND")


def upgrade() -> None:
    for column in ("relation_mark", "relation_drained_mark"):
        op.add_column(
            "live_context_progress",
            sa.Column(column, sa.BigInteger(), nullable=False, server_default="0"),
        )
    op.add_column(
        "live_context_progress",
        sa.Column("relation_marked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE live_context_progress SET relation_mark = 1, relation_marked_at = now() "
        "WHERE boundary_sequence IS NULL"
    )
    op.add_column(
        "live_context_progress",
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.drop_constraint(_LANE_STATE, "live_context_progress", type_="check")
    op.create_check_constraint(
        _LANE_STATE, "live_context_progress", _lane_state((*_STOPPED, "STOPPED_IDLE"))
    )
    op.create_index(
        _INDEX,
        "live_context_progress",
        ["relation_marked_at", "note_id"],
        postgresql_where=sa.text(
            "lane_status = 'ACTIVE' AND relation_mark > relation_drained_mark"
        ),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="live_context_progress")
    # 되돌린 앱은 이 상태를 모릅니다. 멈췄던 회의는 다시 ACTIVE 로 돌아가 이어 봅니다.
    op.execute(
        "UPDATE live_context_progress SET lane_status = 'ACTIVE', lane_failure = NULL "
        "WHERE lane_status = 'STOPPED_IDLE'"
    )
    op.drop_constraint(_LANE_STATE, "live_context_progress", type_="check")
    op.create_check_constraint(_LANE_STATE, "live_context_progress", _lane_state(_STOPPED))
    op.drop_column("live_context_progress", "created_at")
    for column in ("relation_marked_at", "relation_drained_mark", "relation_mark"):
        op.drop_column("live_context_progress", column)
