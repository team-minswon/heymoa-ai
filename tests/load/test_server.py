from datetime import UTC, datetime, timedelta

from heymoa.application.identifiers.tsid import Tsid
from tests.load.server import LoadServer
from tests.load.sessions import Session


async def test_서버_자리는_지금_시각까지_확정된_발화만_풀어_줍니다() -> None:
    started = datetime.now(UTC) - timedelta(seconds=10)
    server = LoadServer([Session(Tsid(1), (1.0, 5.0, 60.0))], started, "발화")

    (discovery,) = await server.discover_meetings()

    assert discovery.max_sequence == 2
