from typing import Any

from sqlalchemy import String, Text, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["LEGACY_COLUMNS", "AnalysisResultRow", "PgAnalysisArchive"]

LEGACY_COLUMNS = ("overview", "action_items", "insights")
"""`sections` 이전의 칼럼들입니다. **안 쓰면 저장이 아예 안 됩니다.**

`0002`가 셋을 `NOT NULL`에 기본값 없이 만들었습니다. 빼고 INSERT하면
`NotNullViolation`입니다.

값도 맞춰 넣습니다. `deploy.sh`는 헬스체크가 실패하면 앱만 되돌리고 마이그레이션은
두는데, 여기가 비어 있으면 되살아난 옛 앱이 빈 문자열을 "끝난 결과"로 읽고 빈 분석을
callback으로 보냅니다.

지우는 시점: 새 앱이 운영에서 확인된 뒤 (APP-316).
"""


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sections: Mapped[dict[str, str]] = mapped_column(JSONB)
    """분석 항목이 늘어도 스키마는 그대로입니다. 읽을 때는 이것만 봅니다."""

    overview: Mapped[str] = mapped_column(Text, default="")
    action_items: Mapped[str] = mapped_column(Text, default="")
    insights: Mapped[str] = mapped_column(Text, default="")


class PgAnalysisArchive(AnalysisArchive):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(AnalysisResultRow).where(AnalysisResultRow.analysis_id == analysis_id)
            )
        return AnalysisResult(sections=row.sections) if row else None

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        # 같은 분석이 겹쳐 두 번 저장될 수 있습니다. 그래서 upsert입니다.
        values = _row_values(result)
        statement = insert(AnalysisResultRow).values(analysis_id=analysis_id, **values)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id], set_=values
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()


def _row_values(result: AnalysisResult) -> dict[str, Any]:
    """`sections`와 옛 칼럼을 같이 채웁니다. 이유는 `LEGACY_COLUMNS`에 있습니다."""
    sections = dict(result.sections)
    return {
        "sections": sections,
        **{name: sections.get(name, "") for name in LEGACY_COLUMNS},
    }
