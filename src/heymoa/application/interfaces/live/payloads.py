from abc import ABC, abstractmethod

from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto

__all__ = ["ApplyRequestWriter"]


class ApplyRequestWriter(ABC):
    @abstractmethod
    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        """한 주기의 판정을 서버에 보낼 요청 바이트로 적습니다."""

    @abstractmethod
    async def write_unprocessable(self, from_sequence: int, to_sequence: int) -> bytes:
        """변경 없이 구간을 처리 불가(`DropReason.UNPROCESSABLE`)로 닫는 요청 바이트를 적습니다."""
