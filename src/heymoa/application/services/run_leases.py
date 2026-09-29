"""분석 실행 소유자가 연결을 쥐지 않고 실행을 가지는 임대의 규칙입니다. 회의·프로젝트 분석이 같이 씁니다.

임대는 시작 때 한 번 적고 늘리지 않습니다. 도는 동안 큐 메시지의 가시성 연장이 이미 소유자가 살아
있다는 신호이고, 한 판 기한이 코드로 강제되니 임대 시각을 넘긴 실행은 죽은 것입니다
(ADR 2026-09-29-analysis-run-lease). 여기 남는 것은 실패로 끝날 때 임대를 곧바로 놓는 것뿐입니다.
"""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import anyio

__all__ = ["holding_lease"]

logger = logging.getLogger(__name__)

_LET_GO_SECONDS = 3.0
"""임대를 놓는 쓰기 하나의 상한입니다. 종료 중이면 ECS stopTimeout 안에서 다른 정리를 밀지 않습니다."""


@asynccontextmanager
async def holding_lease(
    drop: Callable[[], Awaitable[object]], lost: type[Exception]
) -> AsyncGenerator[None]:
    """블록이 예외나 취소로 나가면 그 자리에서 임대를 놓습니다.

    놓지 않으면 다음 수신이 임대 만료(한 판 기한 너머)까지 손대지 못합니다. `lost` 는 다른 태스크가 이미
    넘겨받았다는 뜻이라 놓을 임대가 없습니다.
    """
    try:
        yield
    except lost:
        raise
    except BaseException:
        await _let_go(drop)
        raise


async def _let_go(drop: Callable[[], Awaitable[object]]) -> None:
    """못 놓으면 다음 수신이 임대 만료를 기다릴 뿐입니다. 원래 오류를 가리지 않습니다."""
    with anyio.CancelScope(shield=True), anyio.move_on_after(_LET_GO_SECONDS):
        try:
            await drop()
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "끝난 분석 실행의 임대를 못 놓았습니다: error_type=%s", type(error).__name__
            )
