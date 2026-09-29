"""경계에서 예외를 잡는 두 데코레이터입니다. 안쪽 코드는 잡지 않고 올립니다.

`on_error` 는 백그라운드 작업 한 항목의 실패를 그 항목에서 멈추고, `translates` 는 바깥
예외를 우리 예외로 옮깁니다. 웹 표면과 어댑터가 같이 쓰므로 둘 다 보는 이 층에 둡니다.
쓰는 법과 쌓는 순서는 `docs/design/boundaries.md` 입니다.
"""

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from enum import StrEnum
from typing import Any

from heymoa.application.services.failure_sites import failure_where, is_ours, raise_site

__all__ = ["Outcome", "on_error", "translates"]

logger = logging.getLogger(__name__)

type _Kinds = tuple[type[Exception], ...]


class Outcome(StrEnum):
    """한 항목이 어떻게 끝났는지입니다. 부르는 쪽은 이 값으로 갈리고 예외를 보지 않습니다."""

    DONE = "done"
    SKIPPED = "skipped"
    """할 일이 아니었습니다. 다시 해도 같습니다."""
    RETRY = "retry"
    """일시 실패라 다음 주기나 재배달이 다시 합니다."""
    FAILED = "failed"
    """분류하지 못한 실패입니다. 사람이 볼 일입니다."""


def on_error[**P](
    *, skip: _Kinds = (), retry: _Kinds = ()
) -> Callable[[Callable[P, Awaitable[object]]], Callable[P, Coroutine[Any, Any, Outcome]]]:
    """한 항목의 실패를 결과 값으로 바꿉니다. 루프는 그 값을 보고 다음 항목으로 갑니다.

    - `skip`: INFO 한 줄, `SKIPPED`
    - `retry`: 이어지는 동안 첫 줄만 WARNING, 성공하면 INFO 로 회복과 실패 횟수, `RETRY`
    - 그 밖: ERROR 에 위치(`where=`)·스키마 필드, 위치마다 첫 번째만 스택, `FAILED`

    바깥이 이 태스크를 취소하면 그대로 올립니다. 바깥이 아닌 취소는 그 항목의 실패입니다.
    """

    def decorate(work: Callable[P, Awaitable[object]]) -> Callable[P, Coroutine[Any, Any, Outcome]]:
        name = work.__qualname__
        streak = 0

        @functools.wraps(work)
        async def run(*args: P.args, **kwargs: P.kwargs) -> Outcome:
            nonlocal streak
            try:
                await work(*args, **kwargs)
            except asyncio.CancelledError as error:
                if _is_cancelled_from_outside():
                    raise
                return _fail(name, error)
            except skip as error:
                logger.info("건너뜀: task=%s reason=%s", name, type(error).__name__)
                return Outcome.SKIPPED
            except retry as error:
                streak += 1
                if streak == 1:
                    logger.warning(
                        "다음에 다시 합니다: task=%s error_type=%s where=%s",
                        name,
                        type(error).__name__,
                        raise_site(error),
                    )
                return Outcome.RETRY
            except Exception as error:  # noqa: BLE001 — 한 항목의 실패가 루프를 멈추지 않게 하는 자리입니다
                return _fail(name, error)
            if streak:
                logger.info("회복했습니다: task=%s failures=%d", name, streak)
                streak = 0
            return Outcome.DONE

        return run

    return decorate


def _is_cancelled_from_outside() -> bool:
    task = asyncio.current_task()
    return task is None or task.cancelling() > 0


def _fail(name: str, error: BaseException) -> Outcome:
    logger.error(
        "실패했습니다: task=%s error_type=%s %s", name, type(error).__name__, failure_where(error)
    )
    return Outcome.FAILED


def translates[**P, R](
    table: Mapping[type[Exception], Callable[[], Exception]],
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Coroutine[Any, Any, R]]]:
    """바깥 예외를 표의 우리 예외로 옮겨 올립니다. 판정은 하지 않고 이름만 바꿉니다.

    표는 위에서부터 처음 맞는 줄을 씁니다. 옮긴 예외는 원래 메시지를 싣지 않고 `__cause__` 로만
    잇습니다 — 바깥 메시지는 DB 주소나 본문을 담을 수 있습니다. 이미 우리 패키지의 예외는
    옮기지 않고, 표에 없는 예외와 취소도 그대로 올립니다.
    """

    def decorate(call: Callable[P, Awaitable[R]]) -> Callable[P, Coroutine[Any, Any, R]]:
        @functools.wraps(call)
        async def translated(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return await call(*args, **kwargs)
            except Exception as error:
                ours = None if is_ours(error) else _first_match(table, error)
                if ours is None:
                    raise
                raise ours() from error

        return translated

    return decorate


def _first_match(
    table: Mapping[type[Exception], Callable[[], Exception]], error: Exception
) -> Callable[[], Exception] | None:
    return next((ours for kind, ours in table.items() if isinstance(error, kind)), None)
