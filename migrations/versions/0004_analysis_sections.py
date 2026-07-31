"""분석 결과에 sections JSONB를 더합니다 (옛 칼럼은 남깁니다)

Revision ID: 0004
Revises: 0003

항목이 늘 때마다 마이그레이션을 쓰지 않으려는 것입니다. 무엇을 분석할지는
`sections.yml`이 정하고, 거기 블록을 하나 더하면 스키마는 그대로여야 합니다.

**옛 칼럼을 여기서 지우지 않습니다.** `deploy.sh`는 마이그레이션을 컨테이너 교체보다
먼저 돌리고, 헬스체크가 실패하면 **앱만** 되돌립니다. 같은 배포에서 칼럼을 지우면
되살아난 옛 앱이 없는 칼럼을 읽습니다. 지우는 것은 새 앱이 운영에서 확인된 **다음**
배포의 몫입니다 (`deploy/README.md`의 "파괴적 마이그레이션은 두 번에 나눠 올린다").

**옛 행은 옮깁니다.** 보관분은 워치독 재요청의 복구 경로라, 버리면 그 분석들이
처음부터 다시 돕니다.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("overview", "action_items", "insights")

# 칼럼 이름이 이 파일의 상수라 밖에서 온 값이 섞이지 않습니다.
_PAIRS = ", ".join(f"'{name}', {name}" for name in COLUMNS)
TO_JSONB = f"UPDATE analysis_results SET sections = jsonb_build_object({_PAIRS})"  # noqa: S608


def upgrade() -> None:
    op.add_column(
        "analysis_results",
        sa.Column("sections", postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.execute(TO_JSONB)


def downgrade() -> None:
    op.drop_column("analysis_results", "sections")
