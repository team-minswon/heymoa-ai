from sqlalchemy import Text, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa_ai.analysis.domain.entities import AnalysisResult
from heymoa_ai.platform.db.engine import Base

__all__ = ["AnalysisResultRow", "PgResultStore"]


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(primary_key=True)
    overview: Mapped[str] = mapped_column(Text)
    action_items: Mapped[str] = mapped_column(Text)
    insights: Mapped[str] = mapped_column(Text)


class PgResultStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(AnalysisResultRow).where(AnalysisResultRow.analysis_id == analysis_id)
            )
        if row is None:
            return None
        return AnalysisResult(
            overview=row.overview, action_items=row.action_items, insights=row.insights
        )

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        # server 재요청과 원래 요청이 겹쳐 둘 다 끝날 수 있습니다. 두 번째가 터지면 callback이 막힙니다.
        values = {
            "analysis_id": analysis_id,
            "overview": result.overview,
            "action_items": result.action_items,
            "insights": result.insights,
        }
        statement = insert(AnalysisResultRow).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id],
            set_={k: v for k, v in values.items() if k != "analysis_id"},
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()
