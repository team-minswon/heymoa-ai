from abc import ABC, abstractmethod
from datetime import datetime

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedApply

__all__ = ["ApplyRequestWriter"]


class ApplyRequestWriter(ABC):
    @abstractmethod
    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply: ...
