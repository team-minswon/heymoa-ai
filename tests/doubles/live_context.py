from dataclasses import replace

from heymoa.application.dto.live import ClassificationResult, LiveSnapshot
from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    MeetingDiscovery,
)
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from tests.doubles.live_progress import FakeLiveProgressRepository

__all__ = [
    "FakeApplyRequestWriter",
    "FakeContextClassifier",
    "FakeLiveProgressRepository",
    "FakeLiveRuns",
    "FakeLiveSource",
]


class FakeLiveSource(LiveSource):
    def __init__(
        self,
        discoveries: tuple[MeetingDiscovery, ...] = (),
        pages: dict[Tsid, SegmentPage] | None = None,
    ) -> None:
        self.discoveries = discoveries
        self.pages = pages or {}
        self.segment_calls: list[tuple[Tsid, int]] = []

    async def discover_meetings(self) -> tuple[MeetingDiscovery, ...]:
        return self.discoveries

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        return self.pages[note_id]


class FakeLiveRuns(LiveRuns):
    def __init__(
        self,
        snapshot: LiveSnapshot | None = None,
        *,
        apply_result: ApplyResult | None = None,
        recovery_result: ApplyResult | None = None,
    ) -> None:
        self.snapshot_result = snapshot
        self.apply_result = apply_result
        self.recovery_result = recovery_result
        self.apply_calls: list[tuple[Tsid, str, bytes]] = []
        self.recovery_calls: list[tuple[Tsid, str]] = []

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        if self.snapshot_result is None:
            raise AssertionError("snapshot 결과를 넣어야 합니다")
        return self.snapshot_result

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        snapshot = await self.load_snapshot(
            note_id, from_sequence=from_sequence, to_sequence=to_sequence
        )
        return replace(snapshot, window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        if self.apply_result is None:
            raise AssertionError("apply 결과를 넣어야 합니다")
        self.apply_calls.append((note_id, run_key, payload))
        return self.apply_result

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key))
        return self.recovery_result


class FakeApplyRequestWriter(ApplyRequestWriter):
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls: list[tuple[LiveSnapshot, ClassificationResult]] = []

    async def write(self, snapshot: LiveSnapshot, result: ClassificationResult) -> bytes:
        self.calls.append((snapshot, result))
        return self.payload


class FakeContextClassifier(ContextClassifier):
    def __init__(self, result: ClassificationResult) -> None:
        self.result = result
        self.calls: list[tuple[LiveSnapshot, str]] = []

    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        return self.result
