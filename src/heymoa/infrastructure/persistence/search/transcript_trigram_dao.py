from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select

from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Injected, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.records import TranscriptUnitRecord
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["TranscriptTrigramDao"]

_CHANNELS = frozenset({RetrievalChannel.TRIGRAM})

_SCOPE_FIRST_MAX_ROWS = 9000
"""범위 행부터 뽑아 찾는 범위 행 수의 상한입니다."""


@component
class TranscriptTrigramDao(BaseDao, TranscriptReader):
    """표면이 겹치는 전사를 찾습니다. 짧은 용어와 약어가 여기 걸립니다."""

    def __init__(self, database: Injected[TransactionRunner], threshold: float) -> None:
        super().__init__(database)
        self._threshold = threshold

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        if not scope:
            return []
        return await self._matching(scope.note_ids, query, limit)

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        if not note_ids:
            return frozenset()
        return await self._unit_notes(note_ids)

    @error_mapped(UNAVAILABLE)
    @transactional(READ_ONLY)
    def _matching(self, note_ids: Sequence[str], query: str, limit: int) -> list[RetrievedHitDto]:
        """문턱을 넘는 전사 단위를 찾습니다. 범위가 작으면 범위 행부터 뽑고, 크면 표 전체 GIN 을 탑니다."""
        session = current_session()
        session.execute(
            select(func.set_config("pg_trgm.similarity_threshold", str(self._threshold), True))
        )
        unit = TranscriptUnitRecord
        in_scope = unit.note_id.in_(note_ids)
        rows = session.scalar(select(func.count()).where(in_scope)) or 0
        if rows <= _SCOPE_FIRST_MAX_ROWS:
            statement = self._scope_first(in_scope, query, limit)
        else:
            statement = (
                select(unit.note_id, unit.text, func.coalesce(unit.start_ms, 0))
                .where(in_scope, unit.text.op("%")(query))
                .order_by(func.similarity(unit.text, query).desc(), unit.note_id, unit.id)
                .limit(limit)
            )
        return [
            RetrievedHitDto(SearchHitVo(note_id=note_id, text=body, start_ms=start_ms), _CHANNELS)
            for note_id, body, start_ms in session.execute(statement)
        ]

    def _scope_first(self, in_scope: Any, query: str, limit: int) -> Any:
        """범위 행마다 유사도를 한 번 계산해 문턱으로 거릅니다."""
        unit = TranscriptUnitRecord
        scored = (
            select(
                unit.id,
                unit.note_id,
                unit.text,
                unit.start_ms,
                func.similarity(unit.text, query).label("score"),
            )
            .where(in_scope)
            .cte("scope")
            .prefix_with("MATERIALIZED")
        )
        return (
            select(scored.c.note_id, scored.c.text, func.coalesce(scored.c.start_ms, 0))
            .where(scored.c.score >= self._threshold)
            .order_by(scored.c.score.desc(), scored.c.note_id, scored.c.id)
            .limit(limit)
        )

    @error_mapped(UNAVAILABLE)
    @transactional(READ_ONLY)
    def _unit_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """전사 단위가 하나라도 있는 회의를 읽습니다."""
        unit = TranscriptUnitRecord
        statement = select(unit.note_id).where(unit.note_id.in_(note_ids)).distinct()
        return frozenset(current_session().scalars(statement))
