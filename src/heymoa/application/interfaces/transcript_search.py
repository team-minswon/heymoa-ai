from abc import ABC, abstractmethod
from collections.abc import Sequence

from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk

__all__ = ["TextMeasure", "TranscriptSearch"]


class TextMeasure(ABC):
    @abstractmethod
    def size_of(self, text: str) -> int: ...


class TranscriptSearch(ABC):
    """전사에서 비슷한 말을 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다."""

    @abstractmethod
    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        """이 노트의 색인을 통째로 갈아끼웁니다. 빈 목록이면 지웁니다."""

    @abstractmethod
    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[SearchHit]:
        """범위 안에서만 찾습니다. 범위 밖 노트는 결과에 못 나옵니다.

        못 찾으면 `SearchUnavailableError`입니다. 부르는 쪽이 도구 하나의 실패로
        다룰 수 있게, 구현 쪽 예외를 그대로 올리지 않습니다.
        """
