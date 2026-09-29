"""겹침을 Postgres advisory lock으로 막습니다. **인스턴스가 여럿이어도 동작해야 합니다.**

프로세스 안 자물쇠로는 부족합니다 — 워치독 재요청이 다른 인스턴스로 갈 수 있습니다.
"""

import asyncio
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from tests.factories.policies import BUDGET, POOL

ANALYSIS_ID = "01JLOCK000001"
CHAT_ID = "0K9GVJT2C4Q2A"


@pytest.fixture
async def engine(schema: str) -> AsyncGenerator[AsyncEngine]:
    made = create_engine(schema, POOL, BUDGET)
    yield made
    await made.dispose()


async def test_먼저_잡은_쪽만_돈다(engine: AsyncEngine) -> None:
    """두 번째는 거절당하고 조용히 끝냅니다. 기다리지 않습니다."""
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first, flight.claim(ANALYSIS_ID) as second:
        assert (first, second) == (True, False)


async def test_끝나면_다음_요청이_잡는다(engine: AsyncEngine) -> None:
    """워치독 재요청은 받아야 합니다. 보관분이 결과를 다시 보냅니다."""
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first:
        assert first
    async with flight.claim(ANALYSIS_ID) as again:
        assert again


async def test_다른_잡은_서로_안_막는다(engine: AsyncEngine) -> None:
    """키가 다르면 같이 돌아야 합니다. 안 그러면 분석이 한 줄로 섭니다."""
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first, flight.claim("01JLOCK000002") as other:
        assert (first, other) == (True, True)


async def test_턴_잠금은_기다린다(engine: AsyncEngine) -> None:
    """**분석과 다릅니다.** 같은 대화의 두 번째 메시지는 거절이 아니라 차례를 기다립니다.

    거절하면 사용자가 두 번 보낸 메시지 중 하나가 조용히 사라집니다.
    """
    lock = PgTurnLock(engine)
    order: list[str] = []

    async def hold(name: str, seconds: float) -> None:
        async with lock.hold(CHAT_ID):
            order.append(f"start:{name}")
            await asyncio.sleep(seconds)
            order.append(f"end:{name}")

    first = asyncio.create_task(hold("첫째", 0.1))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(hold("둘째", 0.0))
    await asyncio.gather(first, second)

    assert order == ["start:첫째", "end:첫째", "start:둘째", "end:둘째"]


async def test_다른_대화는_서로_안_막는다(engine: AsyncEngine) -> None:
    lock = PgTurnLock(engine)

    async with lock.hold(CHAT_ID):
        async with asyncio.timeout(1):
            async with lock.hold("0OTHERCHAT001"):
                pass
