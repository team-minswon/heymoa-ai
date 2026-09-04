"""attempt 원장의 payload 검사에서 `snapshot_key`·`payload_hash` 를 뺀다.

둘 다 서버 계약에서 사라져 새 앱이 안 채운다(APP-554). 0008 의 CHECK 는 payload 가 있으면
둘도 있어야 한다고 묶어 두어서, 그대로 두면 새 앱의 PREPARED INSERT 가 막힌다.
칸 자체는 되돌린 앱을 위해 한 배포 동안 남기고 다음 배포에서 지운다(`deploy/README.md`).

downgrade 는 새 앱이 남긴 `NULL` 행이 있으면 실패한다. 옛 검사를 되살릴 수 없는 데이터라
downgrade 전에 그 행을 먼저 정리해야 한다.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "live_context_attempts"
_BY_STATUS = "ck_live_attempt_payload_by_status"
_TRIO = "ck_live_attempt_payload_trio"

_OLD_NULL = "snapshot_key IS NULL AND payload IS NULL AND payload_hash IS NULL"
_OLD_PRESENT = "snapshot_key IS NOT NULL AND payload IS NOT NULL AND payload_hash IS NOT NULL"


def _by_status(null: str, present: str) -> str:
    return (
        f"(status = 'RETRYABLE_FAILURE' AND ({null})) OR "
        f"(status IN ('PREPARED', 'UNKNOWN_APPLY_RESULT', 'PROCESSED') AND ({present})) OR "
        "status IN ('ABANDONED', 'STALE')"
    )


def upgrade() -> None:
    op.drop_constraint(_TRIO, _TABLE, type_="check")
    op.drop_constraint(_BY_STATUS, _TABLE, type_="check")
    op.create_check_constraint(
        _BY_STATUS, _TABLE, _by_status("payload IS NULL", "payload IS NOT NULL")
    )


def downgrade() -> None:
    op.drop_constraint(_BY_STATUS, _TABLE, type_="check")
    op.create_check_constraint(_BY_STATUS, _TABLE, _by_status(_OLD_NULL, _OLD_PRESENT))
    op.create_check_constraint(_TRIO, _TABLE, f"({_OLD_NULL}) OR ({_OLD_PRESENT})")
