"""LangGraph checkpoint 표를 Alembic 이 맡습니다 (APP-862).

기동 때 `AsyncPostgresSaver.setup()` 이 만들던 표를 마이그레이션이 만듭니다. 모양은 공식 저장기의
마이그레이션 목록 그대로이고, 이미 있으면 남은 항목만 적용합니다(공식 `setup()` 과 같은 판정).
`checkpoint_migrations` 에 적용 번호를 남겨, 공식 저장기로 되돌려도 `setup()` 이 다시 만들지 않습니다.

라이브러리가 마이그레이션을 더하면 `test_migrations` 가 번호 차이로 실패합니다 — 그때 새 리비전을 씁니다.

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from langgraph.checkpoint.postgres.base import MIGRATIONS

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 인덱스를 CONCURRENTLY 로 만드는 항목이 있어 트랜잭션 밖에서 돌립니다.
    with op.get_context().autocommit_block():
        connection = op.get_bind()
        connection.execute(sa.text(MIGRATIONS[0]))
        applied = connection.scalar(sa.text("SELECT max(v) FROM checkpoint_migrations"))
        start = -1 if applied is None else applied
        for version in range(start + 1, len(MIGRATIONS)):
            connection.execute(sa.text(MIGRATIONS[version]))
            connection.execute(
                sa.text("INSERT INTO checkpoint_migrations (v) VALUES (:v)"), {"v": version}
            )


def downgrade() -> None:
    """채팅 상태가 든 표라 지우지 않습니다. 앱을 되돌리면 공식 저장기가 같은 표를 그대로 씁니다."""
