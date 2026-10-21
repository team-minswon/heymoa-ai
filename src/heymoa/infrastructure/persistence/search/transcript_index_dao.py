from collections.abc import Sequence
from typing import Annotated

from sqlalchemy import delete, exists, func, select

from heymoa.application.interfaces.transcript_search import TranscriptIndexWriter
from heymoa.domain.value_objects.transcript_unit import TranscriptUnitVo
from heymoa.domain.value_objects.unit_kind import UnitKind
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deleted_note_record import DeletedNoteRecord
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
        # 옛 앱이 읽는 칸입니다 (`deploy/README.md` 되돌린 앱과의 호환).
        attributes={} if chunk.start_ms is None else {"start_ms": chunk.start_ms},
        segment_ids=[str(segment.segment_id) for segment in chunk.segments],
        segments=[
            TranscriptUnitSegmentRecord(
                ordinal=ordinal,
                segment_id=str(segment.segment_id),
                # 분석 lane 의 전사에는 sequence 가 없습니다.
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
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        # 덮을 것이 없으면 덮은 것이 아닙니다. 빈 전사에도 커터를 불러야 옛 조각이 지워집니다.
        if not segment_ids:
            return False
        return await self._covers(note_id, frozenset(segment_ids))

    @transactional(READ_ONLY)
    def _covers(self, note_id: str, wanted: frozenset[str]) -> bool:
        """배치가 이 전사를 그대로 덮었는가입니다. **조건은 둘뿐입니다.**

            집합 동등    BATCH 행 발화들의 `segment_id` 합집합 == 지금 전사의 `segment_id` 집합
            임베딩 완비  모든 BATCH 행의 `embedding` 이 채워져 있다

        **부분집합도 상위집합도 거짓입니다.** 모자라면 구멍(복구 경로로 끝난 배치는 행을 안
        남깁니다)이나 꼬리가 빠진 것이고, 넘치면 재분석으로 짧아진 전사에 옛 배치가 남은 것입니다.
        어느 쪽이든 커터가 전량을 다시 자릅니다 — `reindex` 가 kind 를 안 가리고 지우므로 잔존도
        중복도 없습니다.

        **sequence 로는 이 판정을 못 합니다.** 연속성만 보면 꼬리가 빠진 것을 못 잡고, 분석 lane 의
        전사에는 sequence 자체가 없습니다(`segment_id` 뿐). 그래서 부르는 쪽이 덮여야 할 id 집합을
        줍니다.

        임베딩이 비면 벡터 lane 이 `embedding IS NOT NULL` 로 걸러 그 회의가 의미 검색에서
        빕니다 — BATCH 행은 임베딩 없이 먼저 서므로(마지막 apply 직후) 따로 봐야 합니다.
        """
        unit, segment = TranscriptUnitRecord, TranscriptUnitSegmentRecord
        batch = (unit.note_id == note_id, fixed(unit.kind, UnitKind.BATCH))
        # 두 조건을 한 문장에서 읽습니다. 나눠 읽으면 그 사이 커밋된 배치를 섞어 보고 덮였다고 오판합니다.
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
        # 재적재 둘이 겹치면 두 벌이 들어갑니다. 회의 잠금으로 한 줄을 세웁니다.
        lock_note(note_id)
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id == note_id))):
            return
        # **`kind` 를 안 겁니다.** 커터가 도는 것은 실시간 단위가 전사를 다 못 덮었을
        # 때뿐이고(`covered_by_live`), 그때 CHUNK 가 전량을 덮습니다. BATCH 행을 남기면
        # 같은 말이 두 벌 검색됩니다 — 회의가 끝난 시점이라 그 행을 읽을 실시간
        # 소비자도 없습니다.
        session.execute(delete(TranscriptUnitRecord).where(TranscriptUnitRecord.note_id == note_id))
        session.add_all(
            _unit(note_id, chunk, vector, self._embeddings.model)
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
