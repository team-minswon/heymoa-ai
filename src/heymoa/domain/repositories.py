from abc import ABC, abstractmethod
from collections.abc import Sequence

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.embedding import EmbeddedChunk, SearchHit

__all__ = ["AnalysisResultRepository", "TranscriptEmbeddingRepository"]


class AnalysisResultRepository(ABC):
    @abstractmethod
    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    @abstractmethod
    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...


class TranscriptEmbeddingRepository(ABC):
    @abstractmethod
    async def replace(self, note_id: str, chunks: Sequence[EmbeddedChunk]) -> None:
        """이 노트의 임베딩을 통째로 갈아끼웁니다. 빈 목록이면 지우기만 합니다."""

    @abstractmethod
    async def search(
        self, note_ids: Sequence[str], vector: Sequence[float], limit: int
    ) -> list[SearchHit]:
        """**`note_ids` 안에서만 찾습니다.** 이게 워크스페이스 경계입니다."""
