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
    """여러 레인이 같은 조각을 올리면 `channels`에 둘 다 담깁니다."""

    hit: SearchHit
    channels: frozenset[RetrievalChannel]

    def __post_init__(self) -> None:
        if not self.channels:
            raise ValueError("어느 레인이 올렸는지 없습니다")


class TranscriptIndex(ABC):
    """레인이 여럿이어도 색인은 하나입니다. 합쳐 두면 레인마다 같은 조각을 다시 씁니다."""

    @abstractmethod
    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        """이 노트의 단위를 커터 조각으로 통째로 갈아끼웁니다. 빈 목록이면 지웁니다.

        **실시간 lane 이 남긴 단위도 지웁니다.** 여기 오는 것은 그 단위가 전사를 다 못
        덮었을 때뿐이고, 남겨 두면 같은 말이 두 벌 검색됩니다.
        """

    @abstractmethod
    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        """실시간 lane 이 이 전사의 segment 를 **전부** 덮었나입니다.

        **한 건이라도 있으면 참이 아닙니다.** 복구 경로로 끝난 배치는 단위 행을 안
        남기는데, 존재로 판정하면 그 구간만 검색에서 사라지고 아무도 못 봅니다.
        하나라도 안 덮였으면 거짓을 내서 커터가 전량을 덮습니다 — 중복도 공백도 없습니다.

        **덮여야 할 것을 부르는 쪽이 줍니다.** sequence 연속성으로는 전사의 끝을 알 수
        없고, 분석 lane 의 전사에는 sequence 자체가 없습니다.

        참이면 커터를 안 돌립니다. 회의가 끝난 뒤 같은 전사를 다시 자르고 다시
        임베딩하는 것이 색인을 두는 목적과 정반대입니다.
        """


class TranscriptSearch(ABC):
    """전사에서 비슷한 말을 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다."""

    @abstractmethod
    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        """범위 안에서만 찾습니다. 범위 밖 노트는 결과에 못 나옵니다.

        못 찾으면 `SearchUnavailableError`입니다. 부르는 쪽이 도구 하나의 실패로
        다룰 수 있게, 구현 쪽 예외를 그대로 올리지 않습니다.
        """
