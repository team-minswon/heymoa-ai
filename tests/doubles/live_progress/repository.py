from collections.abc import Sequence
from dataclasses import replace

from heymoa.application.dto.live.dispatch import LiveNoteState, LiveProgress, PreparedAttempt
from heymoa.application.dto.live.transitions import DurableTransition
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.domain.value_objects.live_dispatch import (
    TERMINAL_STATUSES,
    WATERMARK_STATUSES,
    AttemptStatus,
    LaneStatus,
    next_retry_count,
)
from tests.doubles.live_progress.reconciliation import reconcile
from tests.doubles.live_progress.validation import (
    advance_retry,
    identity,
    validate_attempt,
    validate_progress,
)


class FakeLiveProgressRepository(LiveProgressRepository):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgress] | None = None,
        attempts: dict[Tsid, PreparedAttempt] | None = None,
    ) -> None:
        self.progress = dict(progress or {})
        self.attempts = dict(attempts or {})
        self._terminal: dict[Tsid, PreparedAttempt] = {}
        self.commits: list[tuple[PreparedAttempt, AttemptStatus, str | None, int | None]] = []
        self._validate_fixtures()

    async def load_progress(self, note_id: Tsid) -> LiveProgress | None:
        return self.progress.get(note_id)

    async def load_state(self, note_id: Tsid) -> LiveNoteState:
        return LiveNoteState(self.progress.get(note_id), self.attempts.get(note_id))

    async def load_states(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteState]:
        return {
            note_id: LiveNoteState(self.progress[note_id], self.attempts.get(note_id))
            for note_id in note_ids
            if note_id in self.progress
        }

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        pending = (
            note_id
            for note_id, progress in self.progress.items()
            if progress.lane_status is LaneStatus.ACTIVE
            and (
                note_id in self.attempts
                or progress.boundary_sequence is None
                or progress.watermark_sequence < progress.boundary_sequence
            )
        )
        return tuple(sorted(pending, key=str))

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress:
        if boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        current = self.progress.get(note_id)
        if current is not None and (
            current.boundary_sequence not in (None, boundary_sequence)
            or current.watermark_sequence > boundary_sequence
        ):
            raise ValueError("종료 경계를 저장할 수 없습니다")
        saved = replace(
            current or LiveProgress(note_id, 0, None), boundary_sequence=boundary_sequence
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

    async def resume_auth_blocked(self) -> tuple[Tsid, ...]:
        resumed = tuple(
            note_id
            for note_id, progress in self.progress.items()
            if progress.lane_status is LaneStatus.BLOCKED_AUTH
        )
        for note_id in resumed:
            await self.resume_lane(note_id)
        return resumed

    async def resume_lane(self, note_id: Tsid) -> LiveProgress:
        current = self.progress.get(note_id)
        if current is None:
            raise ValueError("저장된 lane을 찾을 수 없습니다")
        resumed = replace(current, lane_status=LaneStatus.ACTIVE, lane_failure=None)
        self.progress[note_id] = resumed
        return resumed

    async def find_unresolved_attempt(self, note_id: Tsid) -> PreparedAttempt | None:
        return self.attempts.get(note_id)

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        attempt.require_direct_prepared()
        self._insert_unresolved(attempt)

    async def count_republish(self, attempt: PreparedAttempt) -> PreparedAttempt:
        attempt.require_unresolved_payload()
        current = self.attempts.get(attempt.note_id)
        if current is None or current.run_key != attempt.run_key:
            raise ValueError("재전송을 셀 attempt가 없습니다")
        counted = replace(current, republish_count=current.republish_count + 1)
        self.attempts[attempt.note_id] = counted
        return counted

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        attempt.require_retry()
        current = self.attempts.get(attempt.note_id)
        if current is None:
            if attempt.retry_count != 1:
                raise ValueError("첫 retry count는 1이어야 합니다")
            self._insert_unresolved(attempt)
            return
        advance_retry(current, attempt)
        self.attempts[attempt.note_id] = attempt

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        attempt.require_prepared()
        current = self.attempts.get(attempt.note_id)
        if (
            current is None
            or current.status is not AttemptStatus.RETRYABLE_FAILURE
            or identity(current) != identity(attempt)
            or current.retry_count != attempt.retry_count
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
        attempt.require_shape()
        if status not in {*TERMINAL_STATUSES, AttemptStatus.UNKNOWN_APPLY_RESULT}:
            raise ValueError("commit 가능한 상태를 지정해야 합니다")
        current = self.attempts.get(attempt.note_id)
        if current is None or identity(current) != identity(attempt):
            raise ValueError("저장된 attempt를 찾을 수 없습니다")
        retry_count = next_retry_count(
            current.status, current.retry_count, attempt.retry_count, status
        )
        committed = replace(current, status=status, retry_count=retry_count, failure=failure)
        if status in WATERMARK_STATUSES:
            self._advance_progress(current, watermark_sequence)
        elif status is not AttemptStatus.UNKNOWN_APPLY_RESULT and watermark_sequence is not None:
            raise ValueError("STALE terminal은 watermark를 바꾸지 않습니다")
        self.commits.append((attempt, status, failure, watermark_sequence))
        if status is AttemptStatus.UNKNOWN_APPLY_RESULT:
            self.attempts[attempt.note_id] = committed
        else:
            self.attempts.pop(attempt.note_id)
            self._terminal[attempt.run_key] = committed

    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        await reconcile(self, transition)

    def _insert_unresolved(self, attempt: PreparedAttempt) -> None:
        run_exists = any(current.run_key == attempt.run_key for current in self.attempts.values())
        if attempt.note_id in self.attempts or run_exists or attempt.run_key in self._terminal:
            raise ValueError("unresolved attempt의 note와 run key는 중복될 수 없습니다")
        self.progress.setdefault(attempt.note_id, LiveProgress(attempt.note_id, 0, None))
        self.attempts[attempt.note_id] = attempt

    def _advance_progress(self, attempt: PreparedAttempt, watermark: int | None) -> None:
        if watermark != attempt.to_sequence:
            raise ValueError("watermark는 attempt 종료 sequence와 같아야 합니다")
        current = self.progress.get(attempt.note_id, LiveProgress(attempt.note_id, 0, None))
        if watermark < current.watermark_sequence:
            raise ValueError("watermark는 후퇴할 수 없습니다")
        if current.boundary_sequence is not None and watermark > current.boundary_sequence:
            raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
        self.progress[attempt.note_id] = replace(current, watermark_sequence=watermark)

    def find(self, run_key: Tsid) -> PreparedAttempt | None:
        return next(
            (attempt for attempt in self.attempts.values() if attempt.run_key == run_key),
            self._terminal.get(run_key),
        )

    def _validate_fixtures(self) -> None:
        run_keys: set[Tsid] = set()
        for note_id, progress in self.progress.items():
            if note_id != progress.note_id:
                raise ValueError("progress fixture의 note identity가 일치하지 않습니다")
            validate_progress(progress)
        for note_id, attempt in self.attempts.items():
            if note_id != attempt.note_id:
                raise ValueError("attempt fixture의 note identity가 일치하지 않습니다")
            validate_attempt(attempt)
            if attempt.run_key in run_keys:
                raise ValueError("attempt fixture의 run key는 중복될 수 없습니다")
            run_keys.add(attempt.run_key)
            self.progress.setdefault(note_id, LiveProgress(note_id, 0, None))
