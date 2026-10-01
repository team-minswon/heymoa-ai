from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRecord

__all__ = ["PgVectorSearch"]


class PgVectorSearch(TranscriptSearch):
    """환언이 많은 질의에 셉니다. 표면이 달라도 뜻이 같으면 찾습니다."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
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
            # 코사인 거리로 정렬해야 HNSW 인덱스를 탑니다.
            distance = TranscriptUnitRecord.embedding.cosine_distance(vector)
            start_ms = func.coalesce(TranscriptUnitRecord.start_ms, 0)
            async with self._session_factory() as session:
                rows = await session.execute(
                    select(TranscriptUnitRecord.note_id, TranscriptUnitRecord.text, start_ms)
                    .where(
                        TranscriptUnitRecord.note_id.in_(scope.note_ids),
                        TranscriptUnitRecord.embedding.is_not(None),
                    )
                    .order_by(distance)
                    .limit(limit)
                )
            channels = frozenset({RetrievalChannel.VECTOR})
            return [
                RetrievedHit(SearchHit(note_id=r[0], text=r[1], start_ms=r[2]), channels)
                for r in rows.all()
            ]
        except Exception as exc:
            # 예외 원문을 메시지에 넣지 않습니다. 질의와 전사 본문이 일반 로그에 섞입니다.
            raise SearchUnavailableError(type(exc).__name__) from exc

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """임베딩이 채워진 단위가 있는 회의입니다. 이 레인은 그 단위만 찾습니다."""
        if not note_ids:
            return frozenset()
        try:
            async with self._session_factory() as session:
                rows = await session.execute(
                    select(TranscriptUnitRecord.note_id)
                    .where(
                        TranscriptUnitRecord.note_id.in_(note_ids),
                        TranscriptUnitRecord.embedding.is_not(None),
                    )
                    .distinct()
                )
            return frozenset(row[0] for row in rows.all())
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc
