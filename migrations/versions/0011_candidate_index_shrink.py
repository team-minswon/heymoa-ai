"""후보 색인에 임베딩 출처를 남기고, 스냅샷 사본 칸은 새 앱이 안 써도 되게 기본값을 준다.

사본 칸(`revision`·`kind`·`status`·`evidence`…) 삭제는 **다음 배포의 후속 마이그레이션**이다.
`deploy.sh` 가 컨테이너 교체 전에 upgrade 를 돌리고 실패하면 앱만 되돌리므로, 같은 배포에서
지우면 옛 앱이 없는 칸을 읽는다 (`deploy/README.md`). 이 배포는 새 앱의 INSERT 가 NOT NULL 에
막히지 않게 기본값만 준다.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "candidate_index"

_EMBEDDING_STATUSES = ("PENDING", "EMBEDDED", "ABANDONED")
_ABANDONED_KEY = "embedding_abandoned"

# 0009 가 NOT NULL 로 만든 사본 칸과, 새 앱이 안 채워도 되게 줄 기본값입니다.
_COPIED_COLUMN_DEFAULTS = (("revision", "1"), ("kind", "'FACT'"), ("status", "'OPEN'"))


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
    for column, default in _COPIED_COLUMN_DEFAULTS:
        op.alter_column(_TABLE, column, server_default=sa.text(default))


def downgrade() -> None:
    for column, _ in _COPIED_COLUMN_DEFAULTS:
        op.alter_column(_TABLE, column, server_default=None)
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
