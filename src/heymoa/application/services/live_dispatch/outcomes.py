"""시도의 결과를 로그에 쓰는 자리입니다. 실패는 버리지 않고 다시 들 시각을 정합니다."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.dispatch import ApplyResultDto, AttemptDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.reports import DispatchExecutionReport
from heymoa.domain.value_objects.live_dispatch import (
    AttemptStatus,
    LaneStatus,
    is_exhausted,
    reprocess_delay_seconds,
)

__all__ = ["INTERRUPTED", "AttemptLog", "lane_status_for"]

logger = logging.getLogger(__name__)

INTERRUPTED = "INTERRUPTED"
"""열린 채 남은 시도를 서버가 모를 때의 사유입니다. 프로세스가 apply 전에 죽은 자리입니다."""


class AttemptLog:
    """시도 하나를 `PROCESSED` 나 `FAILED` 로 닫습니다.

    실패는 배달 상한 안이면 워터마크를 그대로 두어 다음 tick 이 같은 구간을 다시 들고,
    상한을 넘으면 워터마크를 전진시켜 대기 칸으로 옮깁니다. 대기 칸의 구간은
    `next_attempt_at` 뒤 폴링이 다시 듭니다. 닫는 선(`close_after_deliveries`)에 닿은 구간은
    여기 오기 전에 `AttemptExecutor` 가 처리 불가로 닫습니다.
    """

    def __init__(
        self,
        repository: LiveProgressRepository,
        lane: LiveLanePolicy,
        clock: Callable[[], datetime],
    ) -> None:
        self._repository = repository
        self._lane = lane
        self._clock = clock

    async def processed(
        self, attempt: AttemptDto, record: dict[str, JsonValue] | None = None
    ) -> AttemptStatus:
        await self._repository.update_attempt_processed(attempt.as_processed(record))
        return AttemptStatus.PROCESSED

    async def failed(
        self,
        attempt: AttemptDto,
        failure: BaseException | str,
        record: dict[str, JsonValue] | None = None,
    ) -> AttemptStatus:
        reason = _failure_of(failure)
        if is_exhausted(attempt.delivery_count, self._lane.delivery_limit):
            delay = reprocess_delay_seconds(
                attempt.delivery_count,
                self._lane.reprocess_backoff_seconds,
                self._lane.reprocess_backoff_max_seconds,
            )
            waiting = attempt.as_failed(
                reason, record=record, next_attempt_at=self._clock() + timedelta(seconds=delay)
            )
            await self._repository.update_attempt_failed(waiting, advance_watermark=True)
        else:
            await self._repository.update_attempt_failed(
                attempt.as_failed(reason, record=record), advance_watermark=False
            )
        return AttemptStatus.FAILED

    async def record_failure(
        self, attempt: AttemptDto, error: BaseException | str
    ) -> DispatchExecutionReport:
        """시도를 먼저 닫고, 재시도로 안 풀리는 실패면 lane 을 세웁니다.

        사이에서 죽어도 열린 시도가 막힌 lane 에 안 남습니다 — lane 이 서기 전이면 다음 tick 이 같은
        실패를 만나 다시 세웁니다.
        """
        lane_status = lane_status_for(error) if isinstance(error, _LANE_BLOCKS) else None
        status = await self.failed(attempt, error)
        if lane_status is not None:
            await self.block_lane(attempt.note_id, lane_status, error)
        return DispatchExecutionReport(status, lane_status, error_type=_failure_of(error))

    async def applied(
        self,
        attempt: AttemptDto,
        result: ApplyResultDto,
        record: dict[str, JsonValue] | None = None,
    ) -> AttemptStatus:
        """서버의 apply 결과를 시도의 결과로 옮깁니다. 거절은 실패이고 같은 경로로 다시 듭니다."""
        if result.status.is_applied:
            return await self.processed(attempt, record)
        return await self.failed(attempt, result.failure or result.status.value, record)

    async def record_meeting_end(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto:
        """회의 종료 경계를 저장하고, 그 회의의 대기 칸을 지금 다시 들게 당깁니다.

        회의 뒤 분석의 준비 판정은 짧게만 기다려서(`readiness_wait`), 대기 칸이 backoff 를 다 채우면
        분석이 먼저 끝납니다. 당기기가 실패해도 경계는 선 채로 두고 대기 칸은 원래 시각에 듭니다.
        """
        progress = await self._repository.update_boundary(note_id, boundary_sequence)
        try:
            await self._repository.update_waiting_attempts_due(note_id, self._clock())
        except Exception as error:  # noqa: BLE001 — 당기지 못해도 backoff 뒤 같은 경로로 듭니다
            logger.warning(
                "회의 종료 때 대기 칸을 당기지 못했습니다: error_type=%s",
                type(error).__name__,
                extra={"note_id": str(note_id)},
            )
        return progress

    async def block_lane(
        self, note_id: Tsid, status: LaneStatus, failure: BaseException | str | None
    ) -> None:
        reason = _failure_of(failure) or status.value
        await self._repository.update_lane_blocked(note_id, status=status, failure=reason)


def _failure_of(failure: BaseException | str | None) -> str:
    if isinstance(failure, BaseException):
        return type(failure).__name__
    return failure or "unknown"


_LANE_BLOCKS = (LiveAuthError, LiveSnapshotStoppedError, LiveContractError)
"""재시도로 안 풀리는 실패입니다. 시도는 `FAILED` 로 닫고 lane 은 `lane_status_for` 자리에 섭니다."""

_LANE_STATUS_BY_ERROR: dict[type[Exception], LaneStatus] = {
    LiveSnapshotStoppedError: LaneStatus.STOPPED_NOT_FOUND,
    LiveAuthError: LaneStatus.BLOCKED_AUTH,
}


def lane_status_for(error: Exception) -> LaneStatus:
    """lane 을 세우는 실패가 어느 상태로 서나입니다. 표에 없으면 계약 위반으로 섭니다.

    어느 실패가 lane 을 세우는지는 부르는 자리가 정합니다 — 같은 예외가 자리에 따라 재시도가
    되기도 합니다.
    """
    return next(
        (status for kind, status in _LANE_STATUS_BY_ERROR.items() if isinstance(error, kind)),
        LaneStatus.BLOCKED_CONTRACT,
    )
