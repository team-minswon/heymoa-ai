from collections.abc import Sequence

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import TranscriptIndex
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.infrastructure.persistence.search.rows import Embeddings, TranscriptEmbeddingRow

__all__ = ["PgTranscriptIndex"]


class PgTranscriptIndex(TranscriptIndex):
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
