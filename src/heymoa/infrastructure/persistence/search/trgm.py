from collections.abc import Sequence
from typing import Annotated

from sqlalchemy import func, select

from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRecord

__all__ = ["PgTrigramSearch"]

_CHANNELS = frozenset({RetrievalChannel.TRIGRAM})


@component
class PgTrigramSearch(PgRepository, TranscriptSearch, purpose=Purpose.CHAT):
    """표면이 겹치는 말에 셉니다. 짧은 용어와 약어가 여기 걸립니다."""

    def __init__(self, database: Annotated[Database, Inject], threshold: float) -> None:
        super().__init__(database)
        self._threshold = threshold

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        if not scope:
            return []
        try:
            return await self._matching(scope.note_ids, query, limit)
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        if not note_ids:
            return frozenset()
        try:
            return await self._unit_notes(note_ids)
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    @transactional(READ_ONLY)
    def _matching(self, note_ids: Sequence[str], query: str, limit: int) -> list[RetrievedHit]:
        """`%` 가 GIN 을 탑니다.

        `WHERE similarity(...) >= 문턱` 으로 쓰면 전수 계산이라 질의당 5초입니다. 문턱은
        `pg_trgm.similarity_threshold` 로 트랜잭션에 걸고 연산자가 그것을 읽습니다.
        """
        session = current_session()
        session.execute(
            select(func.set_config("pg_trgm.similarity_threshold", str(self._threshold), True))
        )
        unit = TranscriptUnitRecord
        score = func.similarity(unit.text, query)
        statement = (
            select(unit.note_id, unit.text, func.coalesce(unit.start_ms, 0))
            .where(unit.note_id.in_(note_ids), unit.text.op("%")(query))
            .order_by(score.desc(), unit.note_id, unit.id)
            .limit(limit)
        )
        return [
            RetrievedHit(SearchHit(note_id=note_id, text=body, start_ms=start_ms), _CHANNELS)
            for note_id, body, start_ms in session.execute(statement)
        ]

    @transactional(READ_ONLY)
    def _unit_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """단위가 하나라도 있는 회의입니다. 트라이그램은 임베딩 없이도 본문을 찾습니다."""
        unit = TranscriptUnitRecord
        statement = select(unit.note_id).where(unit.note_id.in_(note_ids)).distinct()
        return frozenset(current_session().scalars(statement))
