from abc import ABC, abstractmethod
from datetime import datetime

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ApplyPayloadCodec"]


class ApplyPayloadCodec(ABC):
    @abstractmethod
    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: Tsid,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply: ...
