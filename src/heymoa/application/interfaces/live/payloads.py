from abc import ABC, abstractmethod

from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto

__all__ = ["ApplyRequestWriter"]


class ApplyRequestWriter(ABC):
    @abstractmethod
    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        """한 주기의 판정을 서버에 보낼 요청 바이트로 적습니다."""
