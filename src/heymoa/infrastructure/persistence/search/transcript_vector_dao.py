from collections.abc import Sequence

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
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.records import TranscriptUnitRecord
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["TranscriptVectorDao"]

_CHANNELS = frozenset({RetrievalChannel.VECTOR})


@component
class TranscriptVectorDao(BaseDao, TranscriptReader):
    """뜻이 가까운 전사를 임베딩으로 찾습니다. 환언이 많은 질의가 여기 걸립니다."""

    def __init__(
        self,
        database: Injected[TransactionRunner],
        embeddings: Injected[Embeddings],
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    @error_mapped(UNAVAILABLE)
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        """질의와 뜻이 가까운 전사 단위를 찾습니다.

        Raises:
            SearchUnavailableError: 임베딩이나 색인이 일시적으로 실패했을 때입니다.
        """
        if not scope:
            return []
        vector = await self._embeddings.aembed_query(query)
        return await self._nearest(scope.note_ids, vector, limit)

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """임베딩이 채워진 전사 단위가 있는 회의를 읽습니다."""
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
