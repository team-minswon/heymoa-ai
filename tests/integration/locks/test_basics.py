"""서로 다른 프로세스에서도 advisory lock의 기본 규칙을 지킵니다."""

from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.integration.locks.support import ANALYSIS_ID, backend_pid


async def test_먼저_잡은_쪽만_돈다(engine: AsyncEngine) -> None:
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first, flight.claim(ANALYSIS_ID) as second:
        assert (first, second) == (True, False)


async def test_끝나면_다음_요청이_잡는다(engine: AsyncEngine) -> None:
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first:
        assert first
    async with flight.claim(ANALYSIS_ID) as again:
        assert again


async def test_다른_잡은_서로_안_막는다(engine: AsyncEngine) -> None:
    flight = PgSingleFlight(engine)

    async with flight.claim(ANALYSIS_ID) as first, flight.claim("01JLOCK000002") as other:
        assert (first, other) == (True, True)


async def test_try_lock_false는_연결을_폐기하지_않는다(
    engine: AsyncEngine, peer_engine: AsyncEngine
) -> None:
    owner = PgSingleFlight(engine)
    contender = PgSingleFlight(peer_engine)

    async with owner.claim(ANALYSIS_ID) as claimed:
        assert claimed
        before = await backend_pid(peer_engine)
        async with contender.claim(ANALYSIS_ID) as rejected:
            assert not rejected
        after = await backend_pid(peer_engine)

    assert after == before
