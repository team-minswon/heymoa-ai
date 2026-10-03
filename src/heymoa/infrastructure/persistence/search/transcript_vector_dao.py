from collections.abc import Sequence
from typing import Annotated

from sqlalchemy import func, select

from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.records import TranscriptUnitRecord
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["TranscriptVectorDao"]

_CHANNELS = frozenset({RetrievalChannel.VECTOR})


@component
class TranscriptVectorDao(BaseDao, TranscriptReader):
    """환언이 많은 질의에 셉니다. 표면이 달라도 뜻이 같으면 찾습니다."""

    def __init__(
        self,
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    @error_mapped(UNAVAILABLE)
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        """임베딩과 색인의 일시 실패를 `SearchUnavailableError` 로 좁힙니다. 도구 하나의 실패로 끝납니다."""
        if not scope:
            return []
        vector = await self._embeddings.aembed_query(query)
        return await self._nearest(scope.note_ids, vector, limit)

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """임베딩이 채워진 단위가 있는 회의입니다. 이 레인은 그 단위만 찾습니다."""
        if not note_ids:
            return frozenset()
        return await self._embedded_notes(note_ids)

    @transactional(READ_ONLY)
    def _nearest(
        self, note_ids: Sequence[str], vector: list[float], limit: int
    ) -> list[RetrievedHitDto]:
        unit = TranscriptUnitRecord
        statement = (
            select(unit.note_id, unit.text, func.coalesce(unit.start_ms, 0))
            .where(unit.note_id.in_(note_ids), unit.embedding.is_not(None))
            # 코사인 거리로 정렬해야 HNSW 인덱스를 탑니다.
            .order_by(unit.embedding.cosine_distance(vector))
            .limit(limit)
        )
        return [
            RetrievedHitDto(SearchHitVo(note_id=note_id, text=body, start_ms=start_ms), _CHANNELS)
            for note_id, body, start_ms in current_session().execute(statement)
        ]

    @error_mapped(UNAVAILABLE)
    @transactional(READ_ONLY)
    def _embedded_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        unit = TranscriptUnitRecord
        statement = (
            select(unit.note_id)
            .where(unit.note_id.in_(note_ids), unit.embedding.is_not(None))
            .distinct()
        )
        return frozenset(current_session().scalars(statement))
