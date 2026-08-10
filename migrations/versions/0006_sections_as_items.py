"""sections JSONB를 항목 목록 모양으로 바꿉니다

Revision ID: 0006
Revises: 0005

`{"overview": "markdown 덩어리"}`가 `{"overview": [{"content": ..., "evidence": [...]}]}`가
됩니다 (APP-393).

**옛 모양 행은 지웁니다.** 이 표는 워치독 재요청 때 다시 분석하지 않으려는 캐시일 뿐이라,
지워도 재요청이 새로 분석할 뿐입니다. markdown 덩어리를 항목 하나로 감싸는 이관은
근거 없는 가짜 항목을 heymoa-server에 영구 저장시켜서 하지 않습니다.

옛 칼럼(`overview`·`action_items`·`insights`)은 여기서도 안 건드립니다 — 되살아난 앱이
읽는 자리이고 지우는 것은 APP-316입니다.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 값이 배열이 아닌 섹션이 하나라도 있으면 옛 모양입니다.
DROP_STALE = """
DELETE FROM analysis_results
WHERE jsonb_typeof(sections) <> 'object'
   OR EXISTS (
        SELECT 1 FROM jsonb_each(sections) AS section
        WHERE jsonb_typeof(section.value) <> 'array'
   )
"""


def upgrade() -> None:
    op.execute(DROP_STALE)


def downgrade() -> None:
    """되돌리지 않습니다. 지운 캐시는 되살릴 것이 없고, 다시 분석하면 채워집니다."""
