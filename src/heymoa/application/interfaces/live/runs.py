from abc import ABC, abstractmethod

from heymoa.application.dto.live.dispatch import ApplyResult
from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveRuns"]


class LiveRuns(ABC):
    @abstractmethod
    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot: ...

    @abstractmethod
    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult: ...

    @abstractmethod
    async def recover_run(
        self, note_id: Tsid, *, run_key: str, expected_payload_hash: str
    ) -> ApplyResult | None: ...
