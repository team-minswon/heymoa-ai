"""턴 하나짜리 조회 창구가 같은 회의의 명제를 두 번 읽지 않는가.

지도를 실은 턴에서 모델이 명제를 열면 같은 피드를 처음부터 다시 읽게 됩니다.
"""

from heymoa.application.services.turn_context import TurnScopedContext
from tests.doubles.ports import Sources

NOTE = "0NOTE00000001"


async def test_같은_회의의_명제는_한_턴에_한_번만_읽는다() -> None:
    source = Sources()
    scoped = TurnScopedContext(source)

    await scoped.read_proposals(NOTE)
    await scoped.read_proposals(NOTE)

    assert source.asked == [f"proposals:{NOTE}"]


async def test_전사_구간은_감싼_창구에서_읽는다() -> None:
    source = Sources()

    await TurnScopedContext(source).read_lines(NOTE, first=3, last=5)

    assert source.asked == [f"lines:{NOTE}:3-5"]
