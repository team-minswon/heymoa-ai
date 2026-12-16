"""메서드에서 나온 오류를 대응표대로 우리 오류로 바꾸는 데코레이터입니다."""

import functools
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from typing import Any

__all__ = ["ErrorMap", "error_mapped"]

ErrorMap = Mapping[type[BaseException] | tuple[type[BaseException], ...], type[Exception]]
"""바깥 오류(하나 또는 여럿)에서 우리 오류로 가는 대응표입니다. 앞에서부터 맞추므로 좁은 것을 먼저 둡니다."""


def error_mapped[**P, R](
    errors: ErrorMap,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Coroutine[Any, Any, R]]]:
    """대응표에서 처음 맞는 우리 오류로 바꿔 올립니다.

    바꾼 오류의 메시지에는 원래 오류의 이름만 담습니다. 표에 없는 예외는 그대로 올립니다.
    """

    def decorate(method: Callable[P, Awaitable[R]]) -> Callable[P, Coroutine[Any, Any, R]]:
        @functools.wraps(method)
        async def call(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return await method(*args, **kwargs)
            except Exception as error:
                for source, target in errors.items():
                    if isinstance(error, source):
                        raise target(type(error).__name__) from error
                raise

        return call

    return decorate
