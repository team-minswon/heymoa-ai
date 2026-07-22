"""분석 결과를 구조 그대로 보관한다. markdown으로 저장하면 재발송할 때 되돌릴 수 없다."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa_ai.domain.entities.analysis import ActionItem, AnalysisResult, Insight
from heymoa_ai.infrastructure.db import Base

__all__ = ["AnalysisResultRow", "PgResultStore"]


def _dump(result: AnalysisResult) -> dict[str, Any]:
    return {
        "overview": result.overview,
        "action_items": [
            {"content": item.content, "assignee": item.assignee} for item in result.action_items
        ],
        "insights": [{"content": item.content} for item in result.insights],
    }


def _load(data: dict[str, Any]) -> AnalysisResult:
    return AnalysisResult(
        overview=data.get("overview", ""),
        action_items=tuple(
            ActionItem(content=i["content"], assignee=i.get("assignee"))
            for i in data.get("action_items", [])
        ),
        insights=tuple(Insight(content=i["content"]) for i in data.get("insights", [])),
    )


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(primary_key=True)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)


class PgResultStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(AnalysisResultRow).where(AnalysisResultRow.analysis_id == analysis_id)
            )
        return None if row is None else _load(row.result)

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        # server 재요청과 원래 요청이 겹쳐 둘 다 끝날 수 있다. 두 번째가 터지면 callback이 막힌다.
        payload = _dump(result)
        statement = insert(AnalysisResultRow).values(analysis_id=analysis_id, result=payload)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id], set_={"result": payload}
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()
