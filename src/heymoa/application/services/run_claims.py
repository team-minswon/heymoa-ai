"""실행 담당을 놓는 정리, 담당을 늘리는 갱신, 사건 이름처럼 회의·프로젝트 분석이 같이 쓰는 조각을 담습니다."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal

import anyio

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["LeaseUnconfirmedError", "RenewalOutcome", "RunEvent", "let_go", "renewing_lease"]

type RunEvent = Literal[
    "takeover_restart", "takeover_interrupt", "busy", "callback_resent", "progress_failed"
]
"""실행 서비스가 관측에 알리는 드문 사건입니다(APP-872). 담당 기한이 지난 실행을 남은 영역부터 다시 돌림 ·
중단으로 닫음 · 담당이 남아 건드리지 않음 · 보관된 종결 결과를 다시 보냄 · 진행 콜백을 보내지 못함."""

type RenewalOutcome = Literal["renewed", "failed", "timed_out", "lost", "unconfirmed"]
"""갱신 한 번의 결과입니다(APP-873). 늘림 · 쓰기 오류(다음 주기에 다시) · 확인 시한까지 쓰기가 안 돌아옴 ·
소유권 상실 · 마지막 성공 뒤 시한이 지나 확인 불가."""

type ReportRenewal = Callable[[RenewalOutcome, float | None], None]
"""결과와, 늘렸을 때는 앞 성공 뒤 지난 초(갱신 시작 시각 기준)입니다. 간격이 길어지면 루프가 멈춘 것이고 선점될 수
있습니다."""

logger = logging.getLogger(__name__)


class LeaseUnconfirmedError(RuntimeError):
    """갱신 쓰기가 연속으로 실패해 임대가 살아 있는지 확인할 수 없습니다."""


@asynccontextmanager
async def renewing_lease(
    renew: Callable[[], Awaitable[object]],
    policy: LeaseRenewalPolicy | None,
    run_id: Tsid,
    *,
    conflict: type[Exception],
    claimed_at: float | None = None,
    report: ReportRenewal | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[None]:
    """블록이 도는 동안 주기마다 `renew` 로 담당 기한을 늘립니다. `policy` 가 None 이면 늘리지 않습니다.

    `renew` 가 `conflict` 를 올리면 블록을 취소하고 그 예외를 그대로 올립니다. 그 밖의 쓰기 오류는 다음 주기에
    다시 하되, 마지막 성공 뒤 정책의 시간만큼 늘리지 못했으면 `LeaseUnconfirmedError` 를 올립니다.

    Args:
        claimed_at: claim 쓰기를 시작한 `monotonic` 시각입니다. 첫 확인 예산이 여기서 시작하고, 비우면 블록 시작 시각입니다.
    """
    if policy is None:
        yield
        return
    try:
        async with anyio.create_task_group() as group:
            group.start_soon(
                _renew_until_cancelled,
                renew,
                policy,
                run_id,
                conflict,
                report,
                sleep,
                monotonic,
                monotonic() if claimed_at is None else claimed_at,
            )
            yield
            group.cancel_scope.cancel()
    except BaseExceptionGroup as grouped:
        raise unwrap_error(grouped) from None


async def _renew_until_cancelled(
    renew: Callable[[], Awaitable[object]],
    policy: LeaseRenewalPolicy,
    run_id: Tsid,
    conflict: type[Exception],
    report: ReportRenewal | None,
    sleep: Callable[[float], Awaitable[None]],
    monotonic: Callable[[], float],
    renewed_at: float,
) -> None:
    failures = 0
    while True:
        budget = policy.unconfirmed_after_seconds - (monotonic() - renewed_at)
        await sleep(min(policy.every_seconds, max(budget, 0.0)))
        started = monotonic()
        remaining = policy.unconfirmed_after_seconds - (started - renewed_at)
        try:
            await _write_within(renew, max(remaining, 0.0))
        except conflict as error:
            logger.info("담당을 잃어 이 실행을 멈춥니다: run_id=%s reason=%s", run_id, error)
            _report_renewal(report, "lost")
            raise
        except Exception as error:
            failures += 1
            timed_out = isinstance(error, TimeoutError)
            logger.warning(
                "담당 기한을 못 늘렸습니다: run_id=%s failures=%d error_type=%s %s",
                run_id,
                failures,
                type(error).__name__,
                failure_where(error),
            )
            _report_renewal(report, "timed_out" if timed_out else "failed")
            unconfirmed_for = monotonic() - renewed_at
            if unconfirmed_for >= policy.unconfirmed_after_seconds:
                logger.warning(
                    "담당이 살아 있는지 확인할 수 없어 이 실행을 멈춥니다: run_id=%s failures=%d "
                    "unconfirmed_seconds=%.1f",
                    run_id,
                    failures,
                    unconfirmed_for,
                )
                _report_renewal(report, "unconfirmed")
                raise LeaseUnconfirmedError("담당 기한 갱신이 연속 실패했습니다") from error
        else:
            _report_renewal(report, "renewed", started - renewed_at)
            renewed_at = started
            failures = 0


async def _write_within(renew: Callable[[], Awaitable[object]], seconds: float) -> None:
    """쓰기를 따로 띄워 시한만큼만 기다립니다."""
    write = asyncio.ensure_future(renew())
    try:
        done, _ = await asyncio.wait({write}, timeout=seconds)
    finally:
        if not write.done():
            write.cancel()
    if not done:
        raise TimeoutError("담당 기한 갱신이 확인 시한 안에 돌아오지 않았습니다")
    write.result()


def _report_renewal(
    report: ReportRenewal | None, outcome: RenewalOutcome, interval: float | None = None
) -> None:
    """갱신을 관측에 알리고 실패는 삼킵니다."""
    if report is None:
        return
    try:
        report(outcome, interval)
    except Exception as error:
        logger.debug(
            "담당 갱신 관측 실패: error_type=%s %s", type(error).__name__, failure_where(error)
        )


_LET_GO_SECONDS = 3.0
"""담당을 놓는 쓰기 하나의 상한입니다. 종료 중이면 ECS stopTimeout 안에서 다른 정리를 밀지 않습니다."""


async def let_go(drop: Callable[[], Awaitable[object]], run_id: Tsid) -> None:
    """담당을 놓습니다. 취소 중에도 끝내고, 실패해도 올리지 않아 원래 예외를 가리지 않습니다."""
    with anyio.CancelScope(shield=True), anyio.move_on_after(_LET_GO_SECONDS):
        try:
            await drop()
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "끝난 실행의 담당을 못 놓았습니다: run_id=%s error_type=%s %s",
                run_id,
                type(error).__name__,
                failure_where(error),
            )
