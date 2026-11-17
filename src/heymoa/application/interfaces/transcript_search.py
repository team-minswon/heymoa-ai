from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.entities.transcript import Transcript
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.domain.value_objects.transcript_unit import TranscriptUnitVo

__all__ = [
    "RetrievedHitDto",
    "TextMeasure",
    "TranscriptIndexWriter",
    "TranscriptReader",
    "TranscriptIndexer",
]


class TextMeasure(ABC):
    @abstractmethod
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class RetrievedHitDto:
    """검색 조각 하나와 그것을 올린 레인입니다. 여러 레인이 같은 조각을 올리면 `channels` 에 모두 담깁니다."""

    hit: SearchHitVo
    channels: frozenset[RetrievalChannel]

    def __post_init__(self) -> None:
        if not self.channels:
            raise ValueError("어느 레인이 올렸는지 없습니다")


class TranscriptIndexer(Protocol):
    async def index_transcript(self, note_id: str, transcript: Transcript) -> int:
        """전사를 조각으로 잘라 색인합니다.

        Returns:
            색인한 조각 수입니다. 실시간 lane 이 이미 덮었으면 0 입니다.
        """
        ...


class TranscriptIndexWriter(ABC):
    """전사 단위 색인에 씁니다. 레인이 여럿이어도 색인은 하나입니다.

    저장 실패는 `StorageError` 로 올립니다.
    """

    @abstractmethod
    async def replace_all(self, note_id: str, chunks: Sequence[TranscriptUnitVo]) -> None:
        """이 노트의 단위를 커터 조각으로 통째로 바꿉니다.

        실시간 lane 이 남긴 단위도 지웁니다. 빈 목록이면 모두 지웁니다.
        """

    @abstractmethod
    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        """실시간 lane 의 배치가 이 전사를 그대로 덮었는지 판정합니다.

        배치 발화의 `segment_id` 합집합이 `segment_ids` 와 같고 모든 배치 행의 임베딩이 채워져 있어야
        True 입니다. 부분집합도 상위집합도 False 입니다.

        Args:
            segment_ids: 덮여야 할 전사의 segment id 입니다.
        """


class TranscriptReader(ABC):
    """전사에서 비슷한 말을 찾습니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        """범위 안에서 비슷한 조각을 찾습니다. 범위 밖 노트는 결과에 나오지 않습니다.

        Raises:
            SearchUnavailableError: 찾지 못했을 때입니다. 구현 쪽 예외를 그대로 올리지 않습니다.
        """

    @abstractmethod
    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """그중 단위가 하나라도 색인된 회의를 돌려줍니다.

        Raises:
            SearchUnavailableError: 읽지 못했을 때입니다.
        """
