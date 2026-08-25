from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk

__all__ = ["RetrievedHit", "TextMeasure", "TranscriptIndex", "TranscriptSearch"]


class TextMeasure(ABC):
    @abstractmethod
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class RetrievedHit:
    """찾은 것과, 그것을 올린 레인입니다.

    융합에서 여러 레인이 같은 조각을 올리면 둘 다 담습니다. 어느 레인이 일하는지
    안 남기면 하이브리드가 나아졌는지를 전체 지표로만 보게 됩니다.
    """

    hit: SearchHit
    channels: frozenset[RetrievalChannel]

    def __post_init__(self) -> None:
        if not self.channels:
            raise ValueError("어느 레인이 올렸는지 없습니다")


class TranscriptIndex(ABC):
    """찾아볼 수 있게 조각을 쌓아 둡니다.

    검색과 갈라 둔 것은 레인이 여럿이어도 색인은 하나이기 때문입니다. 합쳐 두면
    레인마다 같은 조각을 다시 쓰게 됩니다.
    """

    @abstractmethod
    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        """이 노트의 색인을 통째로 갈아끼웁니다. 빈 목록이면 지웁니다."""


class TranscriptSearch(ABC):
    """전사에서 비슷한 말을 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다."""

    @abstractmethod
    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        """범위 안에서만 찾습니다. 범위 밖 노트는 결과에 못 나옵니다.

        못 찾으면 `SearchUnavailableError`입니다. 부르는 쪽이 도구 하나의 실패로
        다룰 수 있게, 구현 쪽 예외를 그대로 올리지 않습니다.
        """
