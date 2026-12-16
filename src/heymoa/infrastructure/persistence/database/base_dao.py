"""리포지토리의 바탕과 트랜잭션 경계 데코레이터입니다."""

import functools
from collections.abc import Callable, Coroutine
from typing import Any, Concatenate, ParamSpec, TypeVar, cast

from heymoa.infrastructure.injection import Injected
from heymoa.infrastructure.persistence.database.transaction import READ_WRITE, TransactionOptions
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

__all__ = ["BaseDao", "transactional"]

P = ParamSpec("P")
R = TypeVar("R")
RepositoryT = TypeVar("RepositoryT", bound="BaseDao")


class BaseDao:
    """트랜잭션 경계를 쓰는 리포지토리의 바탕입니다."""

    def __init__(self, database: Injected[TransactionRunner]) -> None:
        self.database = database


def transactional(
    settings: TransactionOptions = READ_WRITE,
) -> Callable[
    [Callable[Concatenate[RepositoryT, P], R]],
    Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]],
]:
    """동기 메서드 `m(self, …) -> R` 을 경계 안에서 도는 `async m(self, …) -> R` 로 바꿉니다.

    경계 안에서 다른 경계 메서드를 같은 트랜잭션으로 부르려면 `Class.method.inline(self, …)` 를 씁니다.

    Args:
        settings: 읽기 전용 · 격리 · 직렬화 실패 재시도 방식입니다.
    """

    def wrap(
        method: Callable[Concatenate[RepositoryT, P], R],
    ) -> Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]]:
        @functools.wraps(method)
        async def call(self: RepositoryT, *args: P.args, **kwargs: P.kwargs) -> R:
            work = functools.partial(method, self, *args, **kwargs)
            return await self.database.run(work, settings, method.__qualname__)

        call.inline = method  # type: ignore[attr-defined]
        call.settings = settings  # type: ignore[attr-defined]
        return cast("Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]]", call)

    return wrap
