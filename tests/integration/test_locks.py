"""겹침을 Postgres advisory lock으로 막습니다. **인스턴스가 여럿이어도 동작해야 합니다.**

프로세스 안 자물쇠로는 부족합니다 — 워치독 재요청이 다른 인스턴스로 갈 수 있습니다.
"""

from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.factories.policies import BUDGET, POOL

ANALYSIS_ID = "01JLOCK000001"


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
