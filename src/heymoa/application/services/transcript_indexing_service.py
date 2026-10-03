import logging

from heymoa.application.interfaces.transcript_search import TextMeasure, TranscriptIndexWriter
from heymoa.domain.entities.transcript import Transcript

__all__ = ["TranscriptIndexingService"]

logger = logging.getLogger(__name__)


class TranscriptIndexingService:
    def __init__(
        self, index: TranscriptIndexWriter, measure: TextMeasure, max_chunk_size: int
    ) -> None:
        self._index = index
        self._measure = measure
        self._max_chunk_size = max_chunk_size

    async def index_transcript(self, note_id: str, transcript: Transcript) -> int:
        """색인한 조각 수를 돌려줍니다. 실시간 lane 이 이미 덮었으면 0 입니다."""
        segment_ids = tuple(str(segment.segment_id) for segment in transcript.segments)
        if await self._index.exists_covering_batches(note_id, segment_ids):
            # 실시간 cycle 이 전사를 배치로 빈틈없이 나눠 임베딩까지 마쳤습니다. 여기서
            # 다시 자르면 같은 전사를 두 벌 색인하고 임베딩을 두 번 삽니다.
            logger.info("실시간 단위가 전사를 덮어 조각 커터를 건너뜁니다: note_id=%s", note_id)
            return 0
        chunks = transcript.chunks(max_size=self._max_chunk_size, measure=self._measure.size_of)
        # 전사가 비어도 부릅니다. 다시 분석해서 짧아졌으면 옛 조각이 남으면 안 됩니다.
        await self._index.replace_all(note_id, chunks)
        return len(chunks)
