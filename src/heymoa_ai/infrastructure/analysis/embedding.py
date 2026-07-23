"""전사를 임베딩해 적재합니다.

**도메인에 포트를 안 만듭니다.** 부르는 쪽(분석 그래프)도 infrastructure라 안쪽으로
나갈 이유가 없습니다. 타입만 필요해서 Protocol을 같은 레이어에 둡니다.
"""

from typing import Any, Protocol

from heymoa_ai.domain.entities.analysis import TranscriptSegment
from heymoa_ai.infrastructure.analysis.chunking import chunk_segments
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore

__all__ = ["OpenAIEmbedder", "TranscriptEmbedder"]


class TranscriptEmbedder(Protocol):
    async def embed(self, note_id: str, segments: tuple[TranscriptSegment, ...]) -> int:
        """적재한 청크 수를 돌려줍니다."""
        ...


class OpenAIEmbedder:
    def __init__(self, embeddings: Any, store: PgEmbeddingStore) -> None:
        self._embeddings = embeddings
        self._store = store

    async def embed(self, note_id: str, segments: tuple[TranscriptSegment, ...]) -> int:
        chunks = chunk_segments(segments)
        # 빈 전사여도 `replace`를 부릅니다. 재분석에서 전사가 줄었으면 옛 행이 남아야 안 됩니다.
        vectors = (
            await self._embeddings.aembed_documents([c.text for c in chunks]) if chunks else []
        )
        # `replace`의 advisory lock은 DELETE+INSERT가 **섞이는** 것을 막습니다. 하지만 임베딩
        # API 대기는 그 잠금 밖이라, 같은 노트의 재분석 둘이 겹치면 **나중에 끝난 쪽이 이깁니다** —
        # 제출 순서가 아니라 완료 순서입니다. 오래된 재분석이 늦게 끝나면 옛 청크가 남을 수 있습니다.
        #
        # ponytail: 진짜 "최신이 이긴다"는 요청에 순서 신호(분석 시각·시퀀스)가 있어야 합니다.
        # 지금 `CreateAnalysisRequest`에 없어서 못 닫습니다. 겹친 재분석은 드물고(같은 노트를
        # 동시에 두 번), 다음 분석이 자연 복구합니다. 유의미해지면 payload에 순서를 더해 컬럼으로 겁니다.
        await self._store.replace(note_id, chunks, vectors)
        return len(chunks)
