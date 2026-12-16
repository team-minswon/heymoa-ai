from dataclasses import replace

from heymoa.application.dto.live import ClassificationResultDto, LiveSnapshotDto
from heymoa.application.dto.live.dispatch import (
    ApplyResultDto,
    MeetingDiscoveryDto,
)
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from tests.doubles.live_progress import FakeLiveProgresses

__all__ = [
    "FakeApplyRequestWriter",
    "FakeContextClassifier",
    "FakeLiveProgresses",
    "FakeLiveRuns",
    "FakeLiveSource",
    "UNPROCESSABLE_PAYLOAD",
]


class FakeLiveSource(LiveSource):
    """`followed` 는 진행 중 목록 밖 회의의 server 상태입니다. 따라가겠다고 한 것만 실어 줍니다.
    비워 두면 `noteId` 쿼리를 모르는 옛 server 입니다."""

    def __init__(
        self,
        discoveries: tuple[MeetingDiscoveryDto, ...] = (),
        pages: dict[Tsid, SegmentPageDto] | None = None,
        followed: dict[Tsid, MeetingDiscoveryDto] | None = None,
    ) -> None:
        self.discoveries = discoveries
        self.pages = pages or {}
        self.followed = followed or {}
        self.segment_calls: list[tuple[Tsid, int]] = []
        self.discover_calls: list[tuple[Tsid, ...]] = []

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        self.discover_calls.append(following)
        listed = {discovery.note_id for discovery in self.discoveries}
        extra = tuple(
            self.followed[note_id]
            for note_id in dict.fromkeys(following)
            if note_id in self.followed and note_id not in listed
        )
        return self.discoveries + extra

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        self.segment_calls.append((note_id, after_sequence))
        return self.pages[note_id]


class FakeLiveRuns(LiveRuns):
    def __init__(
        self,
        snapshot: LiveSnapshotDto | None = None,
        *,
        apply_result: ApplyResultDto | None = None,
        recovery_result: ApplyResultDto | None = None,
    ) -> None:
        self.snapshot_result = snapshot
        self.apply_result = apply_result
        self.recovery_result = recovery_result
        self.apply_calls: list[tuple[Tsid, str, bytes]] = []
        self.recovery_calls: list[tuple[Tsid, str]] = []

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        if self.snapshot_result is None:
            raise AssertionError("snapshot 결과를 넣어야 합니다")
        return self.snapshot_result

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        snapshot = await self.load_snapshot(
            note_id, from_sequence=from_sequence, to_sequence=to_sequence
        )
        return replace(snapshot, window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResultDto:
        if self.apply_result is None:
            raise AssertionError("apply 결과를 넣어야 합니다")
        self.apply_calls.append((note_id, run_key, payload))
        return self.apply_result

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResultDto | None:
        self.recovery_calls.append((note_id, run_key))
        return self.recovery_result


UNPROCESSABLE_PAYLOAD = b"unprocessable"
"""`FakeApplyRequestWriter` 가 처리 불가로 닫는 요청 자리에 내는 바이트입니다."""


class FakeApplyRequestWriter(ApplyRequestWriter):
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls: list[tuple[LiveSnapshotDto, ClassificationResultDto]] = []
        self.unprocessable_calls: list[tuple[int, int]] = []

    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        self.calls.append((snapshot, result))
        return self.payload

    async def write_unprocessable(self, from_sequence: int, to_sequence: int) -> bytes:
        self.unprocessable_calls.append((from_sequence, to_sequence))
        return UNPROCESSABLE_PAYLOAD


class FakeContextClassifier(ContextClassifier):
    def __init__(self, result: ClassificationResultDto) -> None:
        self.result = result
        self.calls: list[tuple[LiveSnapshotDto, str]] = []

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        self.calls.append((snapshot, run_key))
        return self.result
