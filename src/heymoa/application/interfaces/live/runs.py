from abc import ABC, abstractmethod

from heymoa.application.dto.live.dispatch import ApplyResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveRuns"]


class LiveRuns(ABC):
    @abstractmethod
    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        """배치와 그 앞 맥락, 열린 명제를 읽습니다. 앞 맥락의 길이는 구현이 정합니다."""

    @abstractmethod
    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        """앞 맥락 없이 배치와 열린 명제만 읽습니다. 앞 맥락을 이미 가진 쪽이 씁니다."""

    @abstractmethod
    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResultDto: ...

    @abstractmethod
    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResultDto | None: ...
