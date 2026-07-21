"""pgvector 확장 설치

전사 임베딩(APP-78)이 들어올 자리를 미리 연다. 확장 설치는 테이블과 달리
DB 클러스터 단위 상태라 첫 마이그레이션에 두는 것이 관례다.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    # 확장을 지우면 이걸 쓰는 다른 스키마까지 깨진다. 되돌리지 않는다.
    pass
