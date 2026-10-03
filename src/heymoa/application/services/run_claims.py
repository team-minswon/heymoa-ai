"""끝난 실행의 담당을 놓는 정리입니다. 회의·프로젝트 분석과 실시간 시도가 같이 씁니다."""

import logging
from collections.abc import Awaitable, Callable

import anyio

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.failure_sites import failure_where

__all__ = ["let_go"]

logger = logging.getLogger(__name__)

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
