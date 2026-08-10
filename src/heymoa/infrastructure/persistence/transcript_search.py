from collections.abc import Sequence
from typing import Protocol

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Integer, String, Text, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["DIMENSIONS", "PgVectorTranscriptSearch", "TranscriptEmbeddingRow"]

DIMENSIONS = 1536
"""임베딩 차원입니다. 마이그레이션이 만드는 컬럼과 같아야 합니다."""


class Embeddings(Protocol):
    """텍스트를 벡터로 옮기는 쪽의 최소 모양입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


class TranscriptEmbeddingRow(Base):
    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(32), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(BigInteger)
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))


class PgVectorTranscriptSearch(TranscriptSearch):
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings

    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        vectors = (
            await self._embeddings.aembed_documents([chunk.text for chunk in chunks])
            if chunks
            else []
        )
        async with self._session_factory() as session:
            # 재적재 둘이 겹치면 두 벌이 들어갑니다. 트랜잭션 잠금으로 한 줄을 세웁니다.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:note_id))"), {"note_id": note_id}
            )
            await session.execute(
                delete(TranscriptEmbeddingRow).where(TranscriptEmbeddingRow.note_id == note_id)
            )
            session.add_all(
                TranscriptEmbeddingRow(
                    note_id=note_id,
                    chunk_index=chunk.index,
                    text=chunk.text,
                    start_ms=chunk.start_ms,
                    embedding=vector,
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            )
            await session.commit()

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[SearchHit]:
        """임베딩과 색인의 실패를 여기서 좁힙니다.

        하나라도 밖으로 새면 이 도구를 부른 턴이 통째로 죽습니다 — 한 메시지에 실린
        형제 호출의 결과까지 같이 버려집니다.
        """
        if not scope:
            return []
        try:
            vector = await self._embeddings.aembed_query(query)
            # 코사인 거리로 정렬해야 HNSW 인덱스를 탑니다.
            distance = TranscriptEmbeddingRow.embedding.cosine_distance(vector)
            async with self._session_factory() as session:
                rows = await session.execute(
                    select(
                        TranscriptEmbeddingRow.note_id,
                        TranscriptEmbeddingRow.text,
                        TranscriptEmbeddingRow.start_ms,
                    )
                    .where(TranscriptEmbeddingRow.note_id.in_(scope.note_ids))
                    .order_by(distance)
                    .limit(limit)
                )
            return [SearchHit(note_id=r[0], text=r[1], start_ms=r[2]) for r in rows.all()]
        except Exception as exc:
            # 예외 원문을 메시지에 넣지 않습니다. 질의와 전사 본문이 일반 로그에 섞입니다.
            raise SearchUnavailableError(type(exc).__name__) from exc
