"""더 들어도 안 풀릴 구간을 처리 불가로 닫습니다(APP-1482).

실패한 시도는 그대로 `FAILED` 로 남기고, **새 run 하나**로 변경 없이 `UNPROCESSABLE` 을 보내 서버에 그
구간을 덮게 합니다. 새 run 을 쓰는 것은 서버가 이미 거절한 run key 를 다시 받지 않아서입니다. 덮인 구간의
대기 칸은 다음 확인 때 `is_range_covered` 로 풀립니다.

닫는 시도는 `record` 에 표식(`_CLOSING`)을 들고 섭니다. 응답을 잃어 회수가 결과를 받아도 처리 불가로
닫은 것임을 알아 경보를 한 번 냅니다.
"""

import logging
from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.json_value import JsonValue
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
    is_range_covered,
)

__all__ = ["COVERED", "RangeCloser"]

logger = logging.getLogger(__name__)

COVERED = "COVERED"
"""닫으려던 구간을 그 사이 다른 태스크가 처리했습니다. 닫는 시도를 보내지 않고 이 사유로 접습니다."""

_CLOSING = "unprocessable"
"""닫는 시도의 `record` 열쇠입니다. 값은 닫게 만든 실패 사유입니다."""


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
        self, attempt: AttemptDto, report: DispatchExecutionReport
    ) -> DispatchExecutionReport:
        """실패로 닫힌 시도의 구간을 닫을 때면 닫고, 아니면 받은 보고를 그대로 돌려줍니다.

        회수가 닫는 시도를 처리로 닫았으면 처리 불가로 닫았다고 보고합니다.
        """
        closed_failure = _closing_failure(attempt)
        if closed_failure is not None and report.attempt_status is AttemptStatus.PROCESSED:
            return replace(report, error_type=closed_failure, closed_unprocessable=True)
        if not await self._is_unprocessable(attempt, report):
            return report
        closing = await self._close_range(attempt, report.error_type or "unknown")
        if closing is None:
            return report
        if closing.attempt_status is AttemptStatus.PROCESSED:
            return replace(
                report, attempt_status=AttemptStatus.PROCESSED, closed_unprocessable=True
            )
        # 닫지 못했으면 닫는 run 의 결과가 이 배달의 결과입니다. 열어 뒀으면 그 run 을 부른 쪽이 쥡니다.
        return replace(
            report,
            attempt_status=closing.attempt_status,
            lane_status=closing.lane_status,
            error_type=closing.error_type,
            open_run_key=closing.open_run_key,
        )

    async def _is_unprocessable(self, attempt: AttemptDto, report: DispatchExecutionReport) -> bool:
        """서버에 닿지 못한 실패는 닫지 않습니다. 닫는 요청도 같은 서버로 가서 같이 실패합니다.

        회의 종료는 저장된 진행으로 봅니다. 이번 배달의 스냅숏이 처음 알린 경계도 거기 먼저 저장됩니다.
        """
        if report.attempt_status is not AttemptStatus.FAILED or report.lane_status is not None:
            return False
        if not counts_as_delivery(report.error_type):
            return False
        if is_closing_delivery(attempt.delivery_count, self._lane.close_after_deliveries):
            return True
        if delivery_phase(attempt.delivery_count, self._lane.delivery_limit) is not (
            DeliveryPhase.REPROCESS
        ):
            return False
        progress = await self._repository.find_by_note_id(attempt.note_id)
        return progress is not None and progress.boundary_sequence is not None

    async def _close_range(
        self, failed: AttemptDto, failure: str
    ) -> DispatchExecutionReport | None:
        """닫는 run 을 시도로 세우고 서버에 보냅니다. 못 세웠거나 그 사이 덮였으면 `None` 입니다.

        덮였는지는 시도를 연 뒤에 봅니다. 회의당 열린 시도 하나가 겹침 막이라, 연 뒤에는 다른 태스크가
        같은 구간을 처리할 수 없습니다. 결과를 모르면 시도를 열어 두어 회수가 서버에 되묻습니다.
        """
        closing = AttemptDto(
            self._new_run_key(),
            failed.note_id,
            failed.from_sequence,
            failed.to_sequence,
            delivery_count=failed.delivery_count + 1,
            record=_closing_record(failure),
        )
        if not await self._repository.save_started_attempt(closing):
            return None
        processed = await self._repository.find_processed_ranges_by_note_id(closing.note_id)
        if is_range_covered(closing.from_sequence, closing.to_sequence, processed):
            await self._repository.update_attempt_failed(
                closing.as_failed(COVERED), advance_watermark=False
            )
            return None
        try:
            payload = await self._writer.write_unprocessable(
                closing.from_sequence, closing.to_sequence
            )
            result = await self._runs.apply_run(
                closing.note_id, run_key=closing.run_key.to_string(), payload=payload
            )
        except LiveUnknownApplyResultError as error:
            return DispatchExecutionReport(
                AttemptStatus.STARTED, error_type=type(error).__name__, open_run_key=closing.run_key
            )
        except Exception as error:  # noqa: BLE001 — lane 을 세우는 실패는 세우고, 나머지는 다음 배달이 다시 닫습니다
            logger.warning(
                "처리 불가 구간을 닫지 못했습니다: note_id=%s error_type=%s",
                closing.note_id,
                type(error).__name__,
            )
            return await self._log.record_failure(closing, error)
        status = await self._log.applied(closing, result)
        rejection = None if result.status.is_applied else result.failure or result.status.value
        return DispatchExecutionReport(status, error_type=rejection)


def _closing_record(failure: str) -> dict[str, JsonValue]:
    return {_CLOSING: failure}


def _closing_failure(attempt: AttemptDto) -> str | None:
    """닫는 시도면 닫게 만든 실패 사유, 아니면 `None` 입니다."""
    found = (attempt.record or {}).get(_CLOSING)
    return found if isinstance(found, str) else None
