"""분석 실행 소유자가 연결을 쥐지 않고 실행을 가지는 임대의 규칙입니다. 회의·프로젝트 분석이 같이 씁니다."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import anyio

from heymoa.application.policies.runtime import RunLeasePolicy
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["holding_lease"]

logger = logging.getLogger(__name__)

_LET_GO_SECONDS = 3.0
"""임대를 놓는 쓰기 하나의 상한입니다. 종료 중이면 ECS stopTimeout 안에서 다른 정리를 밀지 않습니다."""

type Renew = Callable[[datetime], Awaitable[object]]
"""임대 만료 시각을 주어진 시각으로 옮깁니다. 소유권을 잃었으면 `lost` 를 올립니다."""


@asynccontextmanager
async def holding_lease(
    renew: Renew,
    policy: RunLeasePolicy,
    clock: Callable[[], datetime],
    lost: type[Exception],
) -> AsyncGenerator[None]:
    """블록이 도는 동안 임대를 늘리고, 예외나 취소로 나가면 그 자리에서 놓습니다.

    놓지 않으면 다음 수신이 임대 만료까지 손대지 못합니다. 늘리다 `lost` 가 나면 다른 태스크가
    실행을 넘겨받은 것이라 블록을 멈추고 그 오류를 올립니다. 다른 연장 실패는 거르고 다음 주기에
    다시 늘립니다 — 임대가 연장 몇 번을 버티게 잡혀 있습니다.
    """
    try:
        async with anyio.create_task_group() as group:
            group.start_soon(_renew_every, renew, policy, clock, lost)
            yield
            group.cancel_scope.cancel()
    except BaseException as error:
        failure = unwrap_error(error) if isinstance(error, BaseExceptionGroup) else error
        if not isinstance(failure, lost):
            await _let_go(renew, clock)
        if failure is error:
            raise
        raise failure from None


async def _renew_every(
    renew: Renew, policy: RunLeasePolicy, clock: Callable[[], datetime], lost: type[Exception]
) -> None:
    while True:
        await anyio.sleep(policy.renew_every_seconds)
        try:
            await renew(clock() + timedelta(seconds=policy.seconds))
        except lost:
            logger.warning("다른 태스크가 분석 실행을 넘겨받아 이 실행을 멈춥니다")
            raise
        except Exception as error:  # noqa: BLE001
            logger.warning("분석 실행 임대를 못 늘렸습니다: error_type=%s", type(error).__name__)


async def _let_go(renew: Renew, clock: Callable[[], datetime]) -> None:
    """못 놓으면 다음 수신이 임대 만료를 기다릴 뿐입니다. 원래 오류를 가리지 않습니다."""
    with anyio.CancelScope(shield=True), anyio.move_on_after(_LET_GO_SECONDS):
        try:
            await renew(clock())
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "끝난 분석 실행의 임대를 못 놓았습니다: error_type=%s", type(error).__name__
            )
