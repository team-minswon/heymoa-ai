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
    """여러 레인이 같은 조각을 올리면 `channels`에 둘 다 담깁니다."""

    hit: SearchHitVo
    channels: frozenset[RetrievalChannel]

    def __post_init__(self) -> None:
        if not self.channels:
            raise ValueError("어느 레인이 올렸는지 없습니다")


class TranscriptIndexer(Protocol):
    async def index_transcript(self, note_id: str, transcript: Transcript) -> int:
        """전사를 조각으로 잘라 색인하고 색인한 조각 수를 돌려줍니다. 실시간 lane 이 이미 덮었으면 0 입니다."""
        ...


class TranscriptIndexWriter(ABC):
    """레인이 여럿이어도 색인은 하나입니다. 합쳐 두면 레인마다 같은 조각을 다시 씁니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def replace_all(self, note_id: str, chunks: Sequence[TranscriptUnitVo]) -> None:
        """이 노트의 단위를 커터 조각으로 통째로 갈아끼웁니다. 빈 목록이면 지웁니다.

        **실시간 lane 이 남긴 단위도 지웁니다.** 여기 오는 것은 그 단위가 전사를 다 못
        덮었을 때뿐이고, 남겨 두면 같은 말이 두 벌 검색됩니다.
        """

    @abstractmethod
    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        """실시간 lane 의 배치가 이 전사를 **그대로** 덮었나입니다. 조건은 둘입니다.

            집합 동등    배치 발화들의 `segment_id` 합집합 == 넘긴 `segment_ids` 집합
            임베딩 완비  모든 배치 행의 임베딩이 채워져 있다

        **부분집합도 상위집합도 거짓입니다.** 모자라면 구멍이나 꼬리가 빠진 것이고,
        넘치면 재분석으로 짧아진 전사에 옛 배치가 남은 것입니다. 어느 쪽이든 커터가
        전량을 다시 자르므로 잔존도 중복도 없습니다.

        **덮여야 할 것을 부르는 쪽이 줍니다.** sequence 로는 이 판정을 못 합니다 —
        연속성만으로는 꼬리를 못 잡고, 분석 lane 의 전사에는 sequence 자체가 없습니다.

        참이면 커터를 안 돌립니다. 회의가 끝난 뒤 같은 전사를 다시 자르고 다시
        임베딩하는 것이 색인을 두는 목적과 정반대입니다.
        """


class TranscriptReader(ABC):
    """전사에서 비슷한 말을 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        """범위 안에서만 찾습니다. 범위 밖 노트는 결과에 못 나옵니다.

        못 찾으면 `SearchUnavailableError`입니다. 부르는 쪽이 도구 하나의 실패로
        다룰 수 있게, 구현 쪽 예외를 그대로 올리지 않습니다.
        """

    @abstractmethod
    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """그중 찾아볼 단위가 하나라도 색인된 회의입니다.

        검색 0건이 「그 말이 없다」인지 「아직 색인이 없다」인지 가를 때 씁니다. 둘을 같은 0건으로
        두면 모델이 색인 전 회의를 「그런 말은 없었다」로 답합니다. 못 읽으면 `SearchUnavailableError` 입니다.
        """
