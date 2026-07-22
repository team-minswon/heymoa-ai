"""전사를 임베딩해 적재합니다.

**도메인에 포트를 안 만듭니다.** 부르는 쪽(분석 그래프)도 infrastructure라 안쪽으로
나갈 이유가 없습니다. 타입만 필요해서 Protocol을 같은 레이어에 둡니다.
"""

import logging
from typing import Any, Protocol

from heymoa_ai.domain.entities.analysis import TranscriptSegment
from heymoa_ai.infrastructure.analysis.chunking import chunk_segments
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore

__all__ = ["OpenAIEmbedder", "TranscriptEmbedder"]

logger = logging.getLogger(__name__)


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
        await self._store.replace(note_id, chunks, vectors)
        logger.info("전사 임베딩을 적재했습니다: note_id=%s chunks=%d", note_id, len(chunks))
        return len(chunks)
