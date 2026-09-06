from abc import ABC, abstractmethod

from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.snapshot import LiveSnapshot

__all__ = ["ApplyRequestWriter"]


class ApplyRequestWriter(ABC):
    @abstractmethod
    async def write(self, snapshot: LiveSnapshot, result: ClassificationResult) -> bytes:
        """한 주기의 판정을 서버에 보낼 요청 바이트로 적습니다."""
