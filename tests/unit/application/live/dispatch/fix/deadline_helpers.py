from collections.abc import Generator
from contextlib import contextmanager

from anyio import Event, sleep_forever
from tests.doubles.live_context import FakeLiveProgressRepository

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import DurableTransition
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus


class OwnCancellation(BaseException):
    pass


class DeadlineScope:
    def __init__(self) -> None:
        self.cancelled_caught = False


class CycleDeadlines:
    def __init__(self) -> None:
        self.calls: list[float] = []

    @contextmanager
    def __call__(self, seconds: float) -> Generator[DeadlineScope]:
        self.calls.append(seconds)
        scope = DeadlineScope()
        try:
            yield scope
        except OwnCancellation as error:
            scope.cancelled_caught = True
            raise TimeoutError from error


class RecordingRepository(FakeLiveProgressRepository):
    def __init__(self, *args, fail_on: str | None = None, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.fail_on = fail_on
        self.reconciliations: list[DurableTransition] = []

    def _fail(self, operation: str) -> None:
        if self.fail_on == operation:
            self.fail_on = None
            raise OwnCancellation

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int):  # type: ignore[no-untyped-def]
        saved = await super().save_boundary(note_id, boundary_sequence)
        self._fail("boundary")
        return saved

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        await super().save_retryable_failure(attempt)
        self._fail("retry")

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        await super().save_prepared(attempt)
        self._fail("prepared")

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        await super().promote_prepared(attempt)
        self._fail("prepared")

    async def block_lane(self, note_id: Tsid, *, status: LaneStatus, failure: str):  # type: ignore[no-untyped-def]
        saved = await super().block_lane(note_id, status=status, failure=failure)
        self._fail("lane")
        return saved

    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None:
        await super().commit_terminal(
            attempt,
            status=status,
            failure=failure,
            watermark_sequence=watermark_sequence,
        )
        self._fail("unknown" if status is AttemptStatus.UNKNOWN_APPLY_RESULT else "terminal")

    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        self.reconciliations.append(transition)
        await super().reconcile_timeout(transition)


class HangingReconciliationRepository(RecordingRepository):
    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        self.reconciliations.append(transition)
        await sleep_forever()


class FailingReconciliationRepository(RecordingRepository):
    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        self.reconciliations.append(transition)
        raise ValueError("reconciliation failed")


class CheckpointReconciliationRepository(RecordingRepository):
    def __init__(self) -> None:
        super().__init__()
        self.entered = Event()
        self.release = Event()
        self.completed = False

    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        self.reconciliations.append(transition)
        self.entered.set()
        await self.release.wait()
        await FakeLiveProgressRepository.reconcile_timeout(self, transition)
        self.completed = True
