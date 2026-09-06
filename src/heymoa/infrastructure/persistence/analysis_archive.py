from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import String, Text, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.domain.entities.analysis import AnalysisResult, MeetingItem
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["LEGACY_COLUMNS", "AnalysisResultRecord", "PgAnalysisArchive"]

LEGACY_COLUMNS = {"overview": "overview", "action_items": "action_items", "insights": "decisions"}
"""`sections` 이전의 칼럼 → 지금 그 자리를 잇는 섹션 키입니다. **안 쓰면 저장이 아예 안 됩니다.**

`0002`가 셋을 `NOT NULL`에 기본값 없이 만들었습니다. 빼고 INSERT하면
`NotNullViolation`입니다.

값도 맞춰 넣습니다. `deploy.sh`는 헬스체크가 실패하면 앱만 되돌리고 마이그레이션은
두는데, 여기가 비어 있으면 되살아난 옛 앱이 빈 문자열을 "끝난 결과"로 읽고 빈 분석을
callback으로 보냅니다. `insights`는 `decisions`가 이어받았습니다.

지우는 시점: 새 앱이 운영에서 확인된 뒤 (APP-316).
"""

_SECTIONS = TypeAdapter(dict[str, tuple[MeetingItem, ...]])
"""JSONB 한 칸과 도메인 항목 사이의 변환입니다. 저장한 모양과 읽는 모양이 한 곳에 있습니다."""


class AnalysisResultRecord(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sections: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """섹션 키 → 항목 목록. 분석 항목이 늘어도 스키마는 그대로입니다."""

    overview: Mapped[str] = mapped_column(Text, default="")
    action_items: Mapped[str] = mapped_column(Text, default="")
    insights: Mapped[str] = mapped_column(Text, default="")


class PgAnalysisArchive(AnalysisArchive):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load_result(self, analysis_id: str) -> AnalysisResult | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(AnalysisResultRecord).where(AnalysisResultRecord.analysis_id == analysis_id)
            )
        if row is None:
            return None
        sections = _decode(row.sections)
        return None if sections is None else AnalysisResult(sections=sections)

    async def save_result(self, analysis_id: str, result: AnalysisResult) -> None:
        # 같은 분석이 겹쳐 두 번 저장될 수 있습니다. 그래서 upsert입니다.
        values = _row_values(result)
        statement = insert(AnalysisResultRecord).values(analysis_id=analysis_id, **values)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRecord.analysis_id], set_=values
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()


def _decode(stored: Any) -> dict[str, tuple[MeetingItem, ...]] | None:
    """**모양이 다르면 `None`입니다 — 보관분이 없는 것과 같이 다뤄 새로 분석합니다.**

    섹션이 문자열이던 시절의 행이 여기 옵니다. 그대로 `AnalysisResult`에 넣으면 항목을
    기대하는 자리(callback wire)로 dict가 흘러가서, 워치독 재요청의 복구 경로가 터집니다.
    """
    try:
        return _SECTIONS.validate_python(stored)
    except ValidationError:
        return None


def _row_values(result: AnalysisResult) -> dict[str, Any]:
    """`sections`와 옛 칼럼을 같이 채웁니다. 이유는 `LEGACY_COLUMNS`에 있습니다."""
    return {
        "sections": _SECTIONS.dump_python(dict(result.sections), mode="json"),
        **{
            column: _as_text(result.sections.get(key, ())) for column, key in LEGACY_COLUMNS.items()
        },
    }


def _as_text(items: tuple[MeetingItem, ...]) -> str:
    """옛 칼럼이 읽던 markdown 목록 모양입니다."""
    return "\n".join(f"- {item.content}" for item in items)
