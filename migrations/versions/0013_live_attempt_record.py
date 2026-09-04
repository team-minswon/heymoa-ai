"""attempt 원장에 주기마다 모델에게 보여 준 것을 남길 `record` 를 더합니다.

관측만 하는 칸이라 NULL 을 허용합니다. 옛 앱은 이 컬럼을 모르고 자기 문장에 나열하지도
않으므로 되돌려도 INSERT 가 그대로 통과합니다. downgrade 는 관측값만 잃습니다.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "live_context_attempts"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("record", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column(_TABLE, "record")
