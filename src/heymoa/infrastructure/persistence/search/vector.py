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
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRecord

__all__ = ["PgVectorSearch"]

_CHANNELS = frozenset({RetrievalChannel.VECTOR})


@component
class PgVectorSearch(PgRepository, TranscriptSearch, purpose=Purpose.CHAT):
    """환언이 많은 질의에 셉니다. 표면이 달라도 뜻이 같으면 찾습니다."""

    def __init__(
        self, database: Annotated[Database, Inject], embeddings: Annotated[Embeddings, Inject]
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        """임베딩과 색인의 실패를 여기서 좁힙니다.

        하나라도 밖으로 새면 이 도구를 부른 턴이 통째로 죽습니다 — 한 메시지에 실린
        형제 호출의 결과까지 같이 버려집니다.
        """
        if not scope:
            return []
        try:
            vector = await self._embeddings.aembed_query(query)
            return await self._nearest(scope.note_ids, vector, limit)
        except Exception as exc:
            # 예외 원문을 메시지에 넣지 않습니다. 질의와 전사 본문이 일반 로그에 섞입니다.
            raise SearchUnavailableError(type(exc).__name__) from exc

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """임베딩이 채워진 단위가 있는 회의입니다. 이 레인은 그 단위만 찾습니다."""
        if not note_ids:
            return frozenset()
        try:
            return await self._embedded_notes(note_ids)
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    @transactional(READ_ONLY)
    def _nearest(
        self, note_ids: Sequence[str], vector: list[float], limit: int
    ) -> list[RetrievedHit]:
        unit = TranscriptUnitRecord
        statement = (
            select(unit.note_id, unit.text, func.coalesce(unit.start_ms, 0))
            .where(unit.note_id.in_(note_ids), unit.embedding.is_not(None))
            # 코사인 거리로 정렬해야 HNSW 인덱스를 탑니다.
            .order_by(unit.embedding.cosine_distance(vector))
            .limit(limit)
        )
        return [
            RetrievedHit(SearchHit(note_id=note_id, text=body, start_ms=start_ms), _CHANNELS)
            for note_id, body, start_ms in current_session().execute(statement)
        ]

    @transactional(READ_ONLY)
    def _embedded_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        unit = TranscriptUnitRecord
        statement = (
            select(unit.note_id)
            .where(unit.note_id.in_(note_ids), unit.embedding.is_not(None))
            .distinct()
        )
        return frozenset(current_session().scalars(statement))
