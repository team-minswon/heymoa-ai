"""advisory lock으로 겹침을 막습니다. 인스턴스가 여럿이어도 동작합니다.

잠금을 쥔 동안 커넥션 하나가 묶입니다. 동시 실행이 늘면 풀 크기도 같이 봐야 합니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.locking import SingleFlight, TurnLock

__all__ = ["PgSingleFlight", "PgTurnLock"]

ANALYSIS_SPACE = 1
TURN_SPACE = 2
"""용도가 다른 잠금이 같은 키로 부딪히지 않게 공간을 나눕니다."""


class PgSingleFlight(SingleFlight):
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        async with self._engine.connect() as connection:
            claimed = bool(
                await connection.scalar(
                    text("SELECT pg_try_advisory_lock(:space, hashtext(:key))"),
                    {"space": ANALYSIS_SPACE, "key": key},
                )
            )
            try:
                yield claimed
            finally:
                if claimed:
                    await connection.execute(
                        text("SELECT pg_advisory_unlock(:space, hashtext(:key))"),
                        {"space": ANALYSIS_SPACE, "key": key},
                    )


class PgTurnLock(TurnLock):
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def hold(self, chat_id: str) -> AsyncGenerator[None]:
        async with self._engine.connect() as connection:
            await connection.execute(
                text("SELECT pg_advisory_lock(:space, hashtext(:key))"),
                {"space": TURN_SPACE, "key": chat_id},
            )
            try:
                yield
            finally:
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:space, hashtext(:key))"),
                    {"space": TURN_SPACE, "key": chat_id},
                )
