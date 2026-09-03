from abc import ABC, abstractmethod
from datetime import datetime

from heymoa.application.dto.live.dispatch import PreparedApply
from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.snapshot import LiveSnapshot

__all__ = ["ApplyRequestWriter"]


class ApplyRequestWriter(ABC):
    @abstractmethod
    async def write(
        self,
        snapshot: LiveSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply: ...
