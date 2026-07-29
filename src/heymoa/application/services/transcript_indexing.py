from heymoa.application.interfaces.transcript_search import TextMeasure, TranscriptSearch
from heymoa.domain.entities.transcript import Transcript

__all__ = ["TranscriptIndexingService"]


class TranscriptIndexingService:
    def __init__(
        self, search: TranscriptSearch, measure: TextMeasure, max_chunk_size: int
    ) -> None:
        self._search = search
        self._measure = measure
        self._max_chunk_size = max_chunk_size

    async def __call__(self, note_id: str, transcript: Transcript) -> int:
        """색인한 조각 수를 돌려줍니다."""
        chunks = transcript.chunks(
            max_size=self._max_chunk_size, measure=self._measure.size_of
        )
        # 전사가 비어도 부릅니다. 다시 분석해서 짧아졌으면 옛 조각이 남으면 안 됩니다.
        await self._search.reindex(note_id, chunks)
        return len(chunks)
