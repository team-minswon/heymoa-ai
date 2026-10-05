"""끝난 실행의 담당을 놓는 정리와, 담당을 둘러싼 사건의 이름입니다. 회의·프로젝트 분석이 같이 씁니다."""

import logging
from collections.abc import Awaitable, Callable
from typing import Literal

import anyio

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.failure_sites import failure_where

__all__ = ["RunEvent", "let_go"]

type RunEvent = Literal["takeover_restart", "takeover_interrupt", "busy", "callback_resent"]
"""실행 서비스가 관측에 알리는 드문 사건입니다(APP-872). 담당 기한이 지난 실행을 처음부터 다시 돌림 ·
중단으로 닫음 · 담당이 남아 건드리지 않음 · 보관된 종결 결과를 다시 보냄."""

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
