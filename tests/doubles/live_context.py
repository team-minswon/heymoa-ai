from datetime import datetime

from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    MeetingDiscovery,
    PreparedApply,
)
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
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
        snapshot: ClassificationSnapshot | None = None,
        *,
        apply_result: ApplyResult | None = None,
        recovery_result: ApplyResult | None = None,
    ) -> None:
        self.snapshot_result = snapshot
        self.apply_result = apply_result
        self.recovery_result = recovery_result
        self.apply_calls: list[tuple[Tsid, str, bytes]] = []
        self.recovery_calls: list[tuple[Tsid, str, str]] = []

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot:
        if self.snapshot_result is None:
            raise AssertionError("snapshot 결과를 넣어야 합니다")
        return self.snapshot_result

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        if self.apply_result is None:
            raise AssertionError("apply 결과를 넣어야 합니다")
        self.apply_calls.append((note_id, run_key, payload))
        return self.apply_result

    async def recover_run(
        self, note_id: Tsid, *, run_key: str, expected_payload_hash: str
    ) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key, expected_payload_hash))
        return self.recovery_result


class FakeApplyRequestWriter(ApplyRequestWriter):
    def __init__(self, prepared: PreparedApply) -> None:
        self.prepared = prepared
        self.calls: list[
            tuple[ClassificationSnapshot, ClassificationResult, str, datetime, datetime]
        ] = []

    async def write(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        self.calls.append((snapshot, result, run_key, run_started_at, run_completed_at))
        return self.prepared


class FakeContextClassifier(ContextClassifier):
    def __init__(self, result: ClassificationResult) -> None:
        self.result = result
        self.calls: list[tuple[ClassificationSnapshot, str]] = []

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: str
    ) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        return self.result
