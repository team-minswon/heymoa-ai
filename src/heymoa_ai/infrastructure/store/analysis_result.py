"""멱등성 캐시 구현.

결과를 markdown이 아니라 구조 그대로 보관한다. 재발송할 때 markdown으로 렌더하는 건
callback을 보내는 쪽 일이고, 여기서 미리 렌더해버리면 구조가 사라져서 되돌릴 수 없다.

upsert를 쓰는 이유는 server가 다시 보낸 요청과 원래 요청이 겹칠 수 있어서다.
둘 다 끝났을 때 두 번째 저장이 실패하면 callback이 나가지 못한다.
"""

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
        payload = _dump(result)
        statement = insert(AnalysisResultRow).values(analysis_id=analysis_id, result=payload)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id], set_={"result": payload}
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()
