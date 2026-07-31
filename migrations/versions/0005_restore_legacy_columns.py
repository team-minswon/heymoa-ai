"""옛 칼럼 셋을 되살립니다 (0004가 지웠던 환경 복구용)

Revision ID: 0005
Revises: 0004

`0004`는 처음에 옛 칼럼을 drop했고, 그 뒤 expand만 하도록 고쳤습니다. 그런데 **alembic은
같은 revision을 다시 실행하지 않습니다.** 옛 `0004`를 이미 적용한 DB는 칼럼이 없는 채로
남고, 새 앱이 그 칼럼을 포함한 SQL을 보내면 `UndefinedColumn`으로 죽습니다.

**이미 있으면 아무것도 안 합니다.** 옛 `0004`를 안 거친 DB에서는 조용히 지나갑니다.

이 리비전은 더하기만 해서 앱 배포와 같이 올려도 됩니다. 지우는 것은 APP-316입니다.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "analysis_results"
COLUMNS = ("overview", "action_items", "insights")

# 칼럼 이름이 이 파일의 상수라 밖에서 온 값이 섞이지 않습니다.
BACKFILL = "UPDATE {table} SET {name} = COALESCE(sections->>'{name}', '')"  # noqa: S608


def _missing() -> tuple[str, ...]:
    present = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(TABLE)}
    return tuple(name for name in COLUMNS if name not in present)


def upgrade() -> None:
    for name in _missing():
        op.add_column(TABLE, sa.Column(name, sa.Text(), nullable=False, server_default=""))
        op.execute(BACKFILL.format(table=TABLE, name=name))


def downgrade() -> None:
    """되돌리지 않습니다.

    이 리비전은 손상된 스키마를 고치는 것이라, 되돌리면 고친 것을 다시 부숩니다.
    칼럼을 정말 지우는 것은 APP-316의 몫이고 그때는 앱이 먼저 안 쓰게 됩니다.
    """
