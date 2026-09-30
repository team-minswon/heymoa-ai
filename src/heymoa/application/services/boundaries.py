"""백그라운드 작업 한 항목의 실패를 그 항목에서 멈추는 경계입니다. 안쪽 코드는 잡지 않고 올립니다.

웹 표면(응답 뒤 실행)과 워커가 같이 쓰므로 둘 다 보는 이 층에 둡니다. 쓰는 법은 `docs/design/boundaries.md` 입니다.
"""

import asyncio
import functools
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Protocol, overload

from heymoa.application.services.failure_sites import failure_where, raise_site
from heymoa.application.services.repeated_failures import FailureStreaks

__all__ = ["on_error"]

logger = logging.getLogger(__name__)

type _Kinds = tuple[type[Exception], ...]


class _OnError(Protocol):
    def __call__[**P](
        self, work: Callable[P, Awaitable[object]], /
    ) -> Callable[P, Coroutine[Any, Any, None]]: ...


@overload
def on_error(*, skip: _Kinds = (), retry: _Kinds = ()) -> _OnError: ...


@overload
def on_error[**P](
    *, skip: _Kinds = (), retry: _Kinds = (), key: Callable[P, str]
) -> Callable[[Callable[P, Awaitable[object]]], Callable[P, Coroutine[Any, Any, None]]]: ...


def on_error(
    *, skip: _Kinds = (), retry: _Kinds = (), key: Callable[..., str] | None = None
) -> _OnError:
    """한 항목의 실패를 로그 한 줄로 남기고 삼킵니다. 루프는 다음 항목으로 갑니다.

    - `skip`: INFO 한 줄
    - `retry`: 항목마다 이어지는 동안 첫 줄만 WARNING, 60초를 넘기면 ERROR 한 번, 성공하면 INFO 로
      회복과 실패 횟수. 접는 규칙은 `FailureStreaks` 하나입니다
    - 그 밖: ERROR 에 위치(`where=`)·스키마 필드, 위치마다 첫 번째만 스택

    `key` 는 인자에서 항목을 가리키는 `note_id=…` 같은 조각을 뽑습니다. 모든 줄에 붙고 접기의 단위가 됩니다.
    바깥이 이 태스크를 취소하면 그대로 올립니다. 바깥이 아닌 취소는 그 항목의 실패입니다.
    """

    def decorate[**P](
        work: Callable[P, Awaitable[object]], /
    ) -> Callable[P, Coroutine[Any, Any, None]]:
        guard = _Guard(work.__qualname__)

        @functools.wraps(work)
        async def run(*args: P.args, **kwargs: P.kwargs) -> None:
            item = "" if key is None else f" {key(*args, **kwargs)}"
            try:
                await work(*args, **kwargs)
            except asyncio.CancelledError as error:
                if _is_cancelled_from_outside():
                    raise
                guard.fail(item, error)
            except skip as error:
                guard.skip(item, error)
            except retry as error:
                guard.retry(item, error)
            except Exception as error:  # noqa: BLE001 — 한 항목의 실패가 루프를 멈추지 않게 하는 자리입니다
                guard.fail(item, error)
            else:
                guard.done(item)

        return run

    return decorate


_MAX_RETRYING_ITEMS = 1024
"""retry 중으로 기억하는 항목 수입니다. 넘치면 오래된 항목의 다음 실패를 새 실패로 찍습니다."""


class _Guard:
    """데코레이트한 작업 하나의 로그 줄과 retry 접기입니다."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._streaks = FailureStreaks(
            level_of=lambda _: logging.WARNING,
            monotonic=time.monotonic,
            max_keys=_MAX_RETRYING_ITEMS,
        )

    def done(self, item: str) -> None:
        failures = self._streaks.clear(item)
        if failures:
            logger.info("회복했습니다: task=%s%s failures=%d", self._name, item, failures)

    def skip(self, item: str, error: Exception) -> None:
        logger.info("건너뜀: task=%s%s reason=%s", self._name, item, type(error).__name__)

    def retry(self, item: str, error: Exception) -> None:
        line = self._streaks.count_failure(item, error)
        if line is not None:
            failing = (
                ""
                if line.failing_seconds is None
                else f" failing_seconds={line.failing_seconds:.0f}"
            )
            logger.log(
                line.level,
                "다음에 다시 합니다: task=%s%s error_type=%s where=%s%s",
                self._name,
                item,
                type(error).__name__,
                raise_site(error),
                failing,
            )

    def fail(self, item: str, error: BaseException) -> None:
        logger.error(
            "실패했습니다: task=%s%s error_type=%s %s",
            self._name,
            item,
            type(error).__name__,
            failure_where(error),
        )


def _is_cancelled_from_outside() -> bool:
    task = asyncio.current_task()
    return task is None or task.cancelling() > 0
