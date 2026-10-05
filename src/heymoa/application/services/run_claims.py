"""실행 담당을 둘러싼 공통 조각입니다 — 끝난 담당을 놓는 정리, 도는 동안 담당을 늘리는 갱신, 사건의 이름.
회의·프로젝트 분석이 같이 씁니다.
"""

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

type RunEvent = Literal["takeover_restart", "takeover_interrupt", "busy", "callback_resent"]
"""실행 서비스가 관측에 알리는 드문 사건입니다(APP-872). 담당 기한이 지난 실행을 처음부터 다시 돌림 ·
중단으로 닫음 · 담당이 남아 건드리지 않음 · 보관된 종결 결과를 다시 보냄."""

type RenewalOutcome = Literal["renewed", "failed", "lost", "unconfirmed"]
"""갱신 한 번의 결과입니다(APP-873). 늘림 · 쓰기 오류(다음 주기에 다시) · 소유권 상실 · 연속 실패로 확인 불가."""

type ReportRenewal = Callable[[RenewalOutcome, float | None], None]
"""결과와, 늘렸을 때는 앞 성공 뒤 지난 초입니다. 간격이 길어지면 루프가 멈춘 것이고 선점될 수 있습니다."""

logger = logging.getLogger(__name__)


class LeaseUnconfirmedError(RuntimeError):
    """갱신 쓰기가 연속 실패해 임대가 살아 있는지 확인할 수 없습니다. 소유권 상실과 같은 길로 실행을 멈춥니다."""


@asynccontextmanager
async def renewing_lease(
    renew: Callable[[], Awaitable[object]],
    policy: LeaseRenewalPolicy | None,
    run_id: Tsid,
    *,
    conflict: type[Exception],
    report: ReportRenewal | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[None]:
    """블록이 도는 동안 주기마다 `renew` 로 담당 기한을 늘립니다. `policy` 가 None 이면 갱신이 없습니다.

    `renew` 가 `conflict` 를 올리면 소유권을 잃은 것이라 블록을 취소하고 그 예외를 그대로 올립니다 —
    부르는 쪽의 기존 Conflict 분기가 받습니다. 그 밖의 쓰기 오류는 다음 주기에 다시 가되, 마지막 성공 뒤
    정책의 시간만큼 못 늘렸으면 `LeaseUnconfirmedError` 로 같은 길을 밟습니다. 블록이 끝나면 갱신도 끝납니다.
    """
    if policy is None:
        yield
        return
    try:
        async with anyio.create_task_group() as group:
            group.start_soon(
                _renew_until_cancelled, renew, policy, run_id, conflict, report, sleep, monotonic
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
) -> None:
    failures = 0
    renewed_at = monotonic()
    while True:
        await sleep(policy.every_seconds)
        # 쓰기가 잠금 대기에 매달려도 확인 시한은 마지막 성공 기준입니다. 넘기면 시한 초과가 실패로 잡힙니다.
        remaining = policy.unconfirmed_after_seconds - (monotonic() - renewed_at)
        try:
            with anyio.fail_after(max(remaining, 0.0)):
                await renew()
        except conflict as error:
            logger.info("담당을 잃어 이 실행을 멈춥니다: run_id=%s reason=%s", run_id, error)
            _report_renewal(report, "lost")
            raise
        except Exception as error:
            failures += 1
            logger.warning(
                "담당 기한을 못 늘렸습니다: run_id=%s failures=%d error_type=%s %s",
                run_id,
                failures,
                type(error).__name__,
                failure_where(error),
            )
            _report_renewal(report, "failed")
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
            now = monotonic()
            _report_renewal(report, "renewed", now - renewed_at)
            renewed_at = now
            failures = 0


def _report_renewal(
    report: ReportRenewal | None, outcome: RenewalOutcome, interval: float | None = None
) -> None:
    """관측 실패가 갱신을 깨지 않게 합니다."""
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
    """담당을 놓습니다. 취소 중에도 끝내고, 실패해도 올리지 않아 원래 예외를 가리지 않습니다.

    못 놓으면 다음 수신이 담당 기한 만료를 기다릴 뿐입니다.
    """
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
