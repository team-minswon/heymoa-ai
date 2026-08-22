from abc import ABC, abstractmethod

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
    ) -> PreparedApply: ...
