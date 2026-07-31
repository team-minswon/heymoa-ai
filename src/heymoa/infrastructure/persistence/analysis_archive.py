from sqlalchemy import String, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["AnalysisResultRow", "PgAnalysisArchive"]


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sections: Mapped[dict[str, str]] = mapped_column(JSONB)
    """분석 항목이 늘어도 스키마는 그대로입니다."""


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
        statement = insert(AnalysisResultRow).values(
            analysis_id=analysis_id, sections=dict(result.sections)
        )
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id],
            set_={"sections": dict(result.sections)},
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()
