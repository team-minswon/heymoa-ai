"""이 인스턴스가 열어 둔 시도를 기억합니다."""

from collections.abc import Callable
from datetime import datetime, timedelta

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch.reports import DispatchExecutionReport
from heymoa.domain.value_objects.live_dispatch import AttemptStatus

__all__ = ["OpenAttempts"]


class OpenAttempts:
    def __init__(self, clock: Callable[[], datetime], stale_after: timedelta) -> None:
        """Args:
        stale_after: 열린 지 이만큼 지난 시도는 남의 것으로 보지 않습니다(`attempt_stale_seconds`).
        """
        self._clock = clock
        self._stale_after = stale_after
        self._run_keys: dict[Tsid, Tsid] = {}

    def retain(self, listed: set[Tsid]) -> None:
        """목록에서 빠진 회의의 기억을 버립니다."""
        self._run_keys = {
            note_id: run_key for note_id, run_key in self._run_keys.items() if note_id in listed
        }

    def record_open(self, attempt: AttemptDto) -> None:
        """이 인스턴스가 시도를 열었다고 적습니다."""
        self._run_keys[attempt.note_id] = attempt.run_key

    def record_outcome(self, attempt: AttemptDto, outcome: DispatchExecutionReport | None) -> None:
        """이 인스턴스가 열어 둔 시도를 기억합니다."""
        if outcome is None or outcome.attempt_status is not AttemptStatus.STARTED:
            self._run_keys.pop(attempt.note_id, None)
            return
        self._run_keys[attempt.note_id] = outcome.open_run_key or attempt.run_key

    def is_held_elsewhere(self, attempt: AttemptDto | None) -> bool:
        """다른 태스크가 이 회의의 시도를 열고 처리 중인지 봅니다.

        오래된 열린 시도와 이 인스턴스가 열어 둔 시도는 남의 것으로 보지 않습니다.
        """
        return (
            attempt is not None
            and self._run_keys.get(attempt.note_id) != attempt.run_key
            and not attempt.is_stale(self._clock(), self._stale_after)
        )
