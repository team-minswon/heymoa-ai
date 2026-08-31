from collections.abc import Sequence

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import TranscriptIndex
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.persistence.search.rows import Embeddings, TranscriptUnitRow

__all__ = ["PgTranscriptIndex"]

_CONTIGUOUS_COVERAGE = text(
    """
    WITH ordered AS (
        SELECT from_sequence,
               LAG(to_sequence) OVER (ORDER BY from_sequence) AS previous_to
        FROM transcript_units
        WHERE note_id = :note_id AND kind = :kind
    )
    SELECT EXISTS (SELECT 1 FROM ordered)
       AND NOT EXISTS (
           SELECT 1 FROM ordered WHERE from_sequence <> COALESCE(previous_to, 0) + 1
       )
    """
)
"""배치 구간이 1 부터 빈틈없이 이어지는가입니다.

**'한 건이라도 있으면' 이 아닙니다.** 복구 경로(`recover`)로 끝난 배치는 snapshot 이 없어
단위 행을 안 남깁니다. 존재로 판정하면 그 구간만 검색에서 사라지고 아무도 못 봅니다.

`from_sequence <> 직전 to_sequence + 1` 하나가 구멍과 겹침을 같이 잡습니다. 겹침을 덮은
것으로 세면 그만큼의 구멍이 상쇄돼 안 보이기 때문입니다. 첫 행은 직전이 없어 1 에서
시작해야 합니다.
"""


class PgTranscriptIndex(TranscriptIndex):
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings

    async def covered_by_live(self, note_id: str) -> bool:
        async with self._session_factory() as session:
            covered = await session.scalar(
                _CONTIGUOUS_COVERAGE, {"note_id": note_id, "kind": UnitKind.BATCH.value}
            )
        return bool(covered)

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
