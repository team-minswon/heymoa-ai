from collections.abc import Sequence

from sqlalchemy import delete, exists, func, select

from heymoa.application.interfaces.search.transcript_search import TranscriptIndexWriter
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo
from heymoa.domain.value_objects.transcript.unit_kind import UnitKind
from heymoa.infrastructure.injection import Injected, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.records import DeletedNoteRecord
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.note_lock import lock_note
from heymoa.infrastructure.persistence.search.records import (
    TranscriptUnitRecord,
    TranscriptUnitSegmentRecord,
)

__all__ = ["TranscriptIndexDao"]


def _unit(
    note_id: str, chunk: TranscriptUnitVo, vector: list[float], model: str
) -> TranscriptUnitRecord:
    return TranscriptUnitRecord(
        note_id=note_id,
        kind=UnitKind.CHUNK.value,
        from_sequence=None,
        to_sequence=None,
        text=chunk.text,
        start_ms=chunk.start_ms,
        embedding=vector,
        embedding_model=model,
        embedding_status="EMBEDDED",
        candidate_ids=[],
        attributes={} if chunk.start_ms is None else {"start_ms": chunk.start_ms},
        segment_ids=[str(segment.segment_id) for segment in chunk.segments],
        segments=[
            TranscriptUnitSegmentRecord(
                ordinal=ordinal,
                segment_id=str(segment.segment_id),
                sequence=None,
                text=segment.text,
                start_ms=segment.start_ms,
            )
            for ordinal, segment in enumerate(chunk.segments, start=1)
        ],
    )


@component
class TranscriptIndexDao(BaseDao, TranscriptIndexWriter):
    def __init__(
        self,
        database: Injected[TransactionRunner],
        embeddings: Injected[Embeddings],
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        if not segment_ids:
            return False
        return await self._covers(note_id, frozenset(segment_ids))

    @transactional(READ_ONLY)
    def _covers(self, note_id: str, wanted: frozenset[str]) -> bool:
        """배치가 이 전사를 그대로 덮었는지 봅니다.

        Args:
            wanted: 덮여야 할 전사의 `segment_id` 집합입니다.

        Returns:
            BATCH 행 발화들의 `segment_id` 합집합이 `wanted` 와 같고, 모든 BATCH 행에 `embedding` 이 있으면 True 입니다.
        """
        unit, segment = TranscriptUnitRecord, TranscriptUnitSegmentRecord
        batch = (unit.note_id == note_id, fixed(unit.kind, UnitKind.BATCH))
        unembedded = exists().where(*batch, unit.embedding.is_(None))
        covered = (
            select(func.array_agg(segment.segment_id.distinct()))
            .join(unit, segment.unit_id == unit.id)
            .where(*batch)
            .scalar_subquery()
        )
        incomplete, segment_ids = current_session().execute(select(unembedded, covered)).one()
        return not incomplete and frozenset(segment_ids or ()) == wanted

    async def replace_all(self, note_id: str, chunks: Sequence[TranscriptUnitVo]) -> None:
        vectors = (
            await self._embeddings.aembed_documents([chunk.text for chunk in chunks])
            if chunks
            else []
        )
        await self._replace(note_id, chunks, vectors)

    @transactional()
    def _replace(
        self, note_id: str, chunks: Sequence[TranscriptUnitVo], vectors: Sequence[list[float]]
    ) -> None:
        session = current_session()
        lock_note(note_id)
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id == note_id))):
            return
        session.execute(delete(TranscriptUnitRecord).where(TranscriptUnitRecord.note_id == note_id))
        session.add_all(
            _unit(note_id, chunk, vector, self._embeddings.model)
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
