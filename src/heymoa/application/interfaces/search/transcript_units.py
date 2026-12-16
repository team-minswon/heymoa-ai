from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["BatchUnitDto", "TranscriptUnitRepository"]


@dataclass(frozen=True, slots=True)
class BatchUnitDto:
    """실시간 cycle 이 명제를 뽑은 구간 하나입니다."""

    note_id: Tsid
    run_key: str
    from_sequence: int
    to_sequence: int
    segments: tuple[UtteranceDto, ...]
    start_ms: int

    @property
    def text(self) -> str:
        return " ".join(segment.text for segment in self.segments)


class TranscriptUnitRepository(ABC):
    """실시간 배치를 전사 단위로 저장합니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def save_batch(self, unit: BatchUnitDto) -> bool:
        """배치 하나를 임베딩 없이 표준 단위로 남깁니다. 같은 구간을 두 번 적어도 행은 하나입니다.

        Returns:
            남겼으면 True 입니다. 삭제된 회의이거나 분석 커터가 이미 정본을 세웠으면 남기지 않고 False
            입니다. 오류가 아닌 정상 건너뜀입니다.
        """

    @abstractmethod
    async def find_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[UtteranceDto, ...]:
        """배치로 남긴 전사 줄을 sequence 순으로 읽습니다. 남기지 못한 줄은 빠지고, 빠진 줄은 부르는 쪽이 확인합니다."""
