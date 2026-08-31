from collections.abc import Sequence

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import TranscriptIndex
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.persistence.search.rows import Embeddings, TranscriptUnitRow

__all__ = ["PgTranscriptIndex"]

_SEGMENT_COVERAGE = text(
    """
    SELECT COALESCE(
        (SELECT array_agg(DISTINCT covered)
         FROM transcript_units, unnest(segment_ids) AS covered
         WHERE note_id = :note_id AND kind = :kind AND embedding IS NOT NULL),
        ARRAY[]::text[]
    ) @> CAST(:segment_ids AS text[])
    """
)
"""배치들이 이 전사의 segment 를 **임베딩까지 마친 채로** 전부 덮었는가입니다.

**sequence 연속성으로는 끝을 모릅니다.** 마지막 배치의 기록이 실패하면 남은 구간은 1 부터
빈틈없이 이어지고, 전사가 거기서 안 끝난다는 것을 sequence 만 봐서는 알 수 없습니다. 분석
lane 의 전사에는 sequence 자체가 없어(`segment_id` 뿐) 끝을 물어볼 자리도 없습니다.

그래서 **부르는 쪽이 덮여야 할 id 목록을 줍니다.** 포함 관계 하나가 구멍과 꼬리를 같이
잡습니다 — 복구 경로(`recover`)로 끝난 배치는 snapshot 이 없어 단위 행을 안 남깁니다.

**임베딩이 없는 행은 안 덮은 것으로 셉니다.** BATCH 행은 임베딩 없이 먼저 서는데(마지막
apply 직후가 그 상태입니다) 벡터 lane 은 `embedding IS NOT NULL` 로 거릅니다. 그 상태에서
커터를 건너뛰면 그 회의가 의미 검색에서 통째로 빕니다.
"""


class PgTranscriptIndex(TranscriptIndex):
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], embeddings: Embeddings
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings

    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        # 덮을 것이 없으면 덮은 것이 아닙니다. 빈 전사에도 커터를 불러야 옛 조각이 지워집니다.
        if not segment_ids:
            return False
        async with self._session_factory() as session:
            covered = await session.scalar(
                _SEGMENT_COVERAGE,
                {
                    "note_id": note_id,
                    "kind": UnitKind.BATCH.value,
                    "segment_ids": list(segment_ids),
                },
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
            # **`kind` 를 안 겁니다.** 커터가 도는 것은 실시간 단위가 전사를 다 못 덮었을
            # 때뿐이고(`covered_by_live`), 그때 CHUNK 가 전량을 덮습니다. BATCH 행을 남기면
            # 같은 말이 두 벌 검색됩니다 — 회의가 끝난 시점이라 그 행을 읽을 실시간
            # 소비자도 없습니다.
            await session.execute(
                delete(TranscriptUnitRow).where(TranscriptUnitRow.note_id == note_id)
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
