from collections.abc import Sequence

from sqlalchemy import delete, exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import TranscriptIndex
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.persistence.search.rows import Embeddings, TranscriptUnitRow

__all__ = ["PgTranscriptIndex"]


class PgTranscriptIndex(TranscriptIndex):
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings

    async def covered_by_live(self, note_id: str) -> bool:
        statement = select(
            exists().where(
                TranscriptUnitRow.note_id == note_id,
                TranscriptUnitRow.kind == UnitKind.BATCH.value,
            )
        )
        async with self._session_factory() as session:
            return bool(await session.scalar(statement))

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
            # **`kind` 를 같이 겁니다.** 안 걸면 실시간 lane 이 남긴 BATCH 행까지 지워서
            # 그 회의의 전사가 검색에서 통째로 사라집니다.
            await session.execute(
                delete(TranscriptUnitRow).where(
                    TranscriptUnitRow.note_id == note_id,
                    TranscriptUnitRow.kind == UnitKind.CHUNK.value,
                )
            )
            session.add_all(
                TranscriptUnitRow(
                    note_id=note_id,
                    kind=UnitKind.CHUNK.value,
                    # 분석 lane 의 전사에는 sequence 가 없고, 커터는 발화 경계와 무관하게
                    # 자릅니다. 정본 연결은 이 lane 에서 비어 있습니다.
                    segment_ids=[],
                    from_sequence=None,
                    to_sequence=None,
                    text=chunk.text,
                    embedding=vector,
                    candidate_ids=[],
                    attributes={"chunk_index": chunk.index, "start_ms": chunk.start_ms},
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            )
            await session.commit()
