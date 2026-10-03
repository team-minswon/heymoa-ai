"""리포지토리 메서드의 트랜잭션 경계입니다. 동기 메서드를 스레드에서 한 트랜잭션으로 돌리고 async 로 돌려줍니다.

방식(읽기 전용 · 격리 · 직렬화 실패 재시도 · 목적)은 `TxSettings` 값 하나로 받습니다. 세션은 인자로
넘기지 않고 `current_session()` 으로 꺼냅니다. 경계 메서드는 동기라 안에서 LLM · 서버 호출을 할 수 없고,
그래서 트랜잭션이 바깥 호출을 기다리는 동안 연결을 쥐는 일이 생기지 않습니다.
"""

import enum
import functools
from collections.abc import Callable, Coroutine
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, TypeVar, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from heymoa.infrastructure.persistence.database.gateway import Database

__all__ = [
    "READ_ONLY",
    "READ_WRITE",
    "SERIALIZABLE",
    "Isolation",
    "PgRepository",
    "Purpose",
    "TxSettings",
    "current_session",
    "database_now",
    "transactional",
]

P = ParamSpec("P")
R = TypeVar("R")
RepositoryT = TypeVar("RepositoryT", bound="PgRepository")

SESSION: ContextVar[Session] = ContextVar("session")
"""경계가 연 세션입니다. 경계 안의 스레드에서만 값이 있습니다."""


class Purpose(enum.StrEnum):
    """DB 연결을 쓰는 목적입니다. 설정이 아니라 관측 태그입니다 — DB 에서 `heymoa-ai:<값>` 으로 보이고
    지표가 이 단위로 갈립니다."""

    LIVE = "live"
    RELATIONS = "relations"
    CHAT = "chat"
    CHECKPOINT = "checkpoint"
    ANALYSIS = "analysis"
    MAINTENANCE = "maintenance"


class Isolation(enum.StrEnum):
    READ_COMMITTED = "READ COMMITTED"
    REPEATABLE_READ = "REPEATABLE READ"
    SERIALIZABLE = "SERIALIZABLE"


@dataclass(frozen=True)
class TxSettings:
    """트랜잭션 하나의 방식입니다. 상한과 목적별 몫은 정책이 채웁니다."""

    read_only: bool = False
    isolation: Isolation = Isolation.READ_COMMITTED
    serialization_retries: int = 0
    """`40001` 직렬화 실패를 처음부터 다시 하는 횟수입니다. `SERIALIZABLE` 에서만 의미가 있습니다."""
    purpose: Purpose | None = None
    """비우면 리포지토리 클래스의 목적을 씁니다."""


READ_ONLY = TxSettings(read_only=True)
READ_WRITE = TxSettings()
SERIALIZABLE = TxSettings(isolation=Isolation.SERIALIZABLE, serialization_retries=3)


def current_session() -> Session:
    """경계 안에서만 부릅니다. 밖에서 부르면 `LookupError` 입니다."""
    return SESSION.get()


def database_now() -> datetime:
    """DB 시계의 지금입니다. 임대는 태스크마다 다른 앱 시계가 아니라 이것으로 적고 판정합니다."""
    return cast(datetime, current_session().scalar(select(func.now())))


class PgRepository:
    """경계를 쓰는 리포지토리의 바탕입니다. 목적은 클래스에 한 번 적습니다.

    `class PgMeetingRuns(PgRepository, MeetingRuns, purpose=Purpose.ANALYSIS)`
    """

    purpose: Purpose

    def __init_subclass__(cls, *, purpose: Purpose | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if purpose is not None:
            cls.purpose = purpose

    def __init__(self, database: "Database") -> None:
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
