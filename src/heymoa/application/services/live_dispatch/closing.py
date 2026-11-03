"""더 들어도 안 풀릴 구간을 처리 불가로 닫습니다(APP-1482).

실패한 시도는 그대로 `FAILED` 로 남기고, **새 run 하나**로 변경 없이 `UNPROCESSABLE` 을 보내 서버에 그
구간을 덮게 합니다. 새 run 을 쓰는 것은 서버가 이미 거절한 run key 를 다시 받지 않아서입니다. 덮인 구간의
대기 칸은 다음 확인 때 `is_range_covered` 로 풀립니다.
"""

import logging
from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveUnknownApplyResultError
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.outcomes import AttemptLog
from heymoa.application.services.live_dispatch.reports import DispatchExecutionReport
from heymoa.domain.value_objects.live_dispatch import (
    AttemptStatus,
    DeliveryPhase,
    counts_as_delivery,
    delivery_phase,
    is_closing_delivery,
)

__all__ = ["RangeCloser"]

logger = logging.getLogger(__name__)


class RangeCloser:
    def __init__(
        self,
        runs: LiveRuns,
        writer: ApplyRequestWriter,
        repository: LiveProgressRepository,
        log: AttemptLog,
        lane: LiveLanePolicy,
        run_key_factory: Callable[[], Tsid],
    ) -> None:
        self._runs = runs
        self._writer = writer
        self._repository = repository
        self._log = log
        self._lane = lane
        self._new_run_key = run_key_factory

    async def close_failed(
        self,
        attempt: AttemptDto,
        report: DispatchExecutionReport,
        boundary_sequence: int | None,
    ) -> DispatchExecutionReport:
        """실패로 닫힌 시도의 구간을 닫을 때면 닫고, 아니면 받은 보고를 그대로 돌려줍니다.

        Args:
            report: 그 시도를 닫은 결과. `FAILED` 이고 lane 을 안 세웠을 때만 봅니다.
            boundary_sequence: 이 시도를 들 때 알던 회의 종료 경계. 있으면 대기 칸의 실패 한 번에 닫습니다.
        """
        if not self._is_unprocessable(attempt, report, boundary_sequence):
            return report
        status = await self._close_range(attempt)
        if status is not AttemptStatus.PROCESSED:
            return report
        return replace(report, attempt_status=status, closed_unprocessable=True)

    def _is_unprocessable(
        self,
        attempt: AttemptDto,
        report: DispatchExecutionReport,
        boundary_sequence: int | None,
    ) -> bool:
        """서버에 닿지 못한 실패는 닫지 않습니다. 닫는 요청도 같은 서버로 가서 같이 실패합니다."""
        if report.attempt_status is not AttemptStatus.FAILED or report.lane_status is not None:
            return False
        if not counts_as_delivery(report.error_type):
            return False
        if is_closing_delivery(attempt.delivery_count, self._lane.close_after_deliveries):
            return True
        phase = delivery_phase(attempt.delivery_count, self._lane.delivery_limit)
        return phase is DeliveryPhase.REPROCESS and boundary_sequence is not None

    async def _close_range(self, failed: AttemptDto) -> AttemptStatus | None:
        """닫는 run 을 시도로 세우고 서버에 보냅니다. 못 닫았으면 그 시도의 상태이고, 못 세웠으면 `None` 입니다.

        결과를 모르면 시도를 열어 두어 회수가 서버에 되묻습니다. 그 밖의 실패는 닫는 시도를 `FAILED` 로
        남기고, 다음 배달이 다시 닫습니다.
        """
        closing = AttemptDto(
            self._new_run_key(),
            failed.note_id,
            failed.from_sequence,
            failed.to_sequence,
            delivery_count=failed.delivery_count + 1,
        )
        if not await self._repository.save_started_attempt(closing):
            return None
        try:
            payload = await self._writer.write_unprocessable(
                closing.from_sequence, closing.to_sequence
            )
            result = await self._runs.apply_run(
                closing.note_id, run_key=closing.run_key.to_string(), payload=payload
            )
        except LiveUnknownApplyResultError:
            return AttemptStatus.STARTED
        except Exception as error:  # noqa: BLE001 — 못 닫으면 다음 배달이 다시 닫습니다
            logger.warning(
                "처리 불가 구간을 닫지 못했습니다: note_id=%s error_type=%s",
                closing.note_id,
                type(error).__name__,
            )
            return await self._log.failed(closing, error)
        return await self._log.applied(closing, result)
