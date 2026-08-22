from dataclasses import replace
from datetime import datetime

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
    PreparedApply,
    PreparedAttempt,
    SegmentPage,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = [
    "FakeApplyPayloadCodec",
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

    async def discover(self) -> tuple[MeetingDiscovery, ...]:
        return self.discoveries

    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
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
        self.apply_calls: list[tuple[Tsid, Tsid, bytes]] = []
        self.recovery_calls: list[tuple[Tsid, Tsid, str]] = []

    async def snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot:
        if self.snapshot_result is None:
            raise AssertionError("snapshot 결과를 넣어야 합니다")
        return self.snapshot_result

    async def apply(self, note_id: Tsid, *, run_key: Tsid, payload: bytes) -> ApplyResult:
        if self.apply_result is None:
            raise AssertionError("apply 결과를 넣어야 합니다")
        self.apply_calls.append((note_id, run_key, payload))
        return self.apply_result

    async def recover(
        self, note_id: Tsid, *, run_key: Tsid, expected_payload_hash: str
    ) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key, expected_payload_hash))
        return self.recovery_result


class FakeApplyPayloadCodec(ApplyPayloadCodec):
    def __init__(self, prepared: PreparedApply) -> None:
        self.prepared = prepared
        self.calls: list[
            tuple[ClassificationSnapshot, ClassificationResult, Tsid, datetime, datetime]
        ] = []

    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: Tsid,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        self.calls.append((snapshot, result, run_key, run_started_at, run_completed_at))
        return self.prepared


class FakeLiveProgressRepository(LiveProgressRepository):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgress] | None = None,
        attempts: dict[Tsid, PreparedAttempt] | None = None,
    ) -> None:
        self.progress = progress or {}
        self.attempts = attempts or {}
        self.commits: list[tuple[PreparedAttempt, AttemptStatus, str | None, int | None]] = []

    async def get(self, note_id: Tsid) -> LiveProgress | None:
        return self.progress.get(note_id)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress:
        current = self.progress.get(note_id)
        if current is not None and current.boundary_sequence not in (None, boundary_sequence):
            raise AssertionError("종료 경계는 바꿀 수 없습니다")
        saved = LiveProgress(
            note_id,
            watermark_sequence=current.watermark_sequence if current is not None else 0,
            boundary_sequence=boundary_sequence,
            lane_status=current.lane_status if current is not None else LaneStatus.ACTIVE,
            lane_failure=current.lane_failure if current is not None else None,
        )
        self.progress[note_id] = saved
        return saved

    async def block_lane(self, note_id: Tsid, *, status: LaneStatus, failure: str) -> LiveProgress:
        if status is LaneStatus.ACTIVE or not failure:
            raise ValueError("차단 상태와 실패 원인이 필요합니다")
        current = self.progress.get(note_id, LiveProgress(note_id, 0, None))
        blocked = replace(current, lane_status=status, lane_failure=failure)
        self.progress[note_id] = blocked
        return blocked

    async def resume_lane(self, note_id: Tsid) -> LiveProgress:
        current = self.progress.get(note_id)
        if current is None:
            raise ValueError("저장된 lane을 찾을 수 없습니다")
        resumed = replace(current, lane_status=LaneStatus.ACTIVE, lane_failure=None)
        self.progress[note_id] = resumed
        return resumed

    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None:
        return self.attempts.get(note_id)

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        if attempt.status is not AttemptStatus.PREPARED or None in (
            attempt.snapshot_key,
            attempt.payload,
            attempt.payload_hash,
        ):
            raise ValueError("완성된 PREPARED attempt가 필요합니다")
        self.attempts[attempt.note_id] = attempt

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        if (
            attempt.status is not AttemptStatus.RETRYABLE_FAILURE
            or any(
                value is not None
                for value in (attempt.snapshot_key, attempt.payload, attempt.payload_hash)
            )
            or attempt.retry_count <= 0
            or attempt.failure is None
        ):
            raise ValueError("payload 전 RETRYABLE_FAILURE attempt가 필요합니다")
        current = self.attempts.get(attempt.note_id)
        if current is not None and (
            current.status is not AttemptStatus.RETRYABLE_FAILURE
            or _identity(current) != _identity(attempt)
            or attempt.retry_count not in (current.retry_count, current.retry_count + 1)
            or (attempt.retry_count == current.retry_count and attempt.failure != current.failure)
        ):
            raise ValueError("retry attempt의 identity와 count는 바꿀 수 없습니다")
        self.attempts[attempt.note_id] = attempt

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        current = self.attempts.get(attempt.note_id)
        if (
            current is None
            or current.status is not AttemptStatus.RETRYABLE_FAILURE
            or _identity(current) != _identity(attempt)
            or current.retry_count != attempt.retry_count
            or attempt.status is not AttemptStatus.PREPARED
            or None in (attempt.snapshot_key, attempt.payload, attempt.payload_hash)
        ):
            raise ValueError("같은 retry attempt만 PREPARED로 승격할 수 있습니다")
        self.attempts[attempt.note_id] = attempt

    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None:
        if status not in (
            AttemptStatus.UNKNOWN_APPLY_RESULT,
            AttemptStatus.STALE,
            AttemptStatus.PROCESSED,
            AttemptStatus.ABANDONED,
        ):
            raise ValueError("commit 가능한 상태를 지정해야 합니다")
        current_attempt = self.attempts.get(attempt.note_id)
        if current_attempt is None:
            raise ValueError("저장된 attempt를 찾을 수 없습니다")
        if _identity(current_attempt) != _identity(attempt):
            raise ValueError("attempt의 identity는 바꿀 수 없습니다")
        retry_count = _committed_retry_count(current_attempt, attempt, status)
        committed = replace(
            current_attempt,
            status=status,
            retry_count=retry_count,
            failure=failure,
        )
        if status in (AttemptStatus.PROCESSED, AttemptStatus.ABANDONED):
            if watermark_sequence != current_attempt.to_sequence:
                raise ValueError("watermark는 attempt 종료 sequence와 같아야 합니다")
            current = self.progress.get(attempt.note_id)
            self.progress[attempt.note_id] = LiveProgress(
                attempt.note_id,
                current_attempt.to_sequence,
                current.boundary_sequence if current is not None else None,
                current.lane_status if current is not None else LaneStatus.ACTIVE,
                current.lane_failure if current is not None else None,
            )
        self.commits.append((attempt, status, failure, watermark_sequence))
        if status is AttemptStatus.UNKNOWN_APPLY_RESULT:
            self.attempts[attempt.note_id] = committed
        else:
            self.attempts.pop(attempt.note_id, None)


def _identity(attempt: PreparedAttempt) -> tuple[Tsid, Tsid, int, int]:
    return (
        attempt.run_key,
        attempt.note_id,
        attempt.from_sequence,
        attempt.to_sequence,
    )


def _committed_retry_count(
    current: PreparedAttempt,
    attempt: PreparedAttempt,
    status: AttemptStatus,
) -> int:
    if current.status is not AttemptStatus.RETRYABLE_FAILURE:
        return current.retry_count
    if status is AttemptStatus.STALE:
        return current.retry_count
    if status is AttemptStatus.ABANDONED and current.retry_count == 2 and attempt.retry_count == 3:
        return attempt.retry_count
    raise ValueError("retry attempt의 terminal count 전이가 올바르지 않습니다")


class FakeContextClassifier(ContextClassifier):
    def __init__(self, result: ClassificationResult) -> None:
        self.result = result
        self.calls: list[tuple[ClassificationSnapshot, Tsid]] = []

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        return self.result
