from abc import ABC, abstractmethod

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import ApplyResult
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveRuns"]


class LiveRuns(ABC):
    @abstractmethod
    async def snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot: ...

    @abstractmethod
    async def apply(self, note_id: Tsid, *, run_key: Tsid, payload: bytes) -> ApplyResult: ...

    @abstractmethod
    async def recover(
        self, note_id: Tsid, *, run_key: Tsid, expected_payload_hash: str
    ) -> ApplyResult | None: ...
