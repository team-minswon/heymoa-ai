"""리포지토리의 바탕과 트랜잭션 경계 데코레이터입니다.

동기 메서드를 스레드에서 한 트랜잭션으로 돌리고 async 로 돌려줍니다. 방식(읽기 전용 · 격리 · 직렬화 실패
재시도 · 목적)은 `TxSettings` 값 하나로 받습니다. 경계 메서드는 동기라 안에서 LLM · 서버 호출을 할 수
없고, 그래서 트랜잭션이 바깥 호출을 기다리는 동안 연결을 쥐는 일이 생기지 않습니다.
"""

import functools
from collections.abc import Callable, Coroutine
from typing import Annotated, Any, Concatenate, ParamSpec, TypeVar, cast

from heymoa.infrastructure.injection import Inject
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.database.transaction import READ_WRITE, Purpose, TxSettings

__all__ = ["PgRepository", "transactional"]

P = ParamSpec("P")
R = TypeVar("R")
RepositoryT = TypeVar("RepositoryT", bound="PgRepository")


class PgRepository:
    """경계를 쓰는 리포지토리의 바탕입니다. 목적은 클래스에 한 번 적습니다.

    `class PgMeetingRuns(PgRepository, MeetingRuns, purpose=Purpose.ANALYSIS)`
    """

    purpose: Purpose

    def __init_subclass__(cls, *, purpose: Purpose | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if purpose is not None:
            cls.purpose = purpose

    def __init__(self, database: Annotated[Database, Inject]) -> None:
        self.database = database


def transactional(
    settings: TxSettings = READ_WRITE,
) -> Callable[
    [Callable[Concatenate[RepositoryT, P], R]],
    Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]],
]:
    """동기 메서드 `m(self, …) -> R` 을 경계 안에서 도는 `async m(self, …) -> R` 로 바꿉니다.

    반환은 `functools.wraps` 가 이름 · 원본(`__wrapped__`)을 남긴 async 함수입니다.

    경계 안에서 다른 경계 메서드를 같은 트랜잭션으로 부르려면 `Class.method.inline(self, …)` 를
    씁니다. 새 트랜잭션을 열지 않고 지금 것에 합류합니다.
    """

    def wrap(
        method: Callable[Concatenate[RepositoryT, P], R],
    ) -> Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]]:
        @functools.wraps(method)
        async def call(self: RepositoryT, *args: P.args, **kwargs: P.kwargs) -> R:
            purpose = settings.purpose or self.purpose
            work = functools.partial(method, self, *args, **kwargs)
            return await self.database.run(work, settings, purpose, method.__qualname__)

        call.inline = method  # type: ignore[attr-defined]
        call.settings = settings  # type: ignore[attr-defined]
        return cast("Callable[Concatenate[RepositoryT, P], Coroutine[Any, Any, R]]", call)

    return wrap
