"""과금되는 실행을 케이스당 한 번으로 묶는 층입니다.

여기가 초록이면 소비자가 몇이든, 그 케이스가 성공하든 실패하든 모델 호출 횟수가 같습니다.
"""

import pytest

from tests.evaluation.execution import MISSING_KEY, Once, require_api_key


class _BoomError(Exception):
    """케이스 실행이 터진 것을 흉내 냅니다."""


async def test_성공한_케이스는_아홉_번_불러도_한_번만_돈다() -> None:
    calls: list[str] = []
    once: Once[str, str] = Once()

    async def make() -> str:
        calls.append("run")
        return "답"

    for _ in range(9):
        await once.run("케이스", make)

    assert len(calls) == 1


async def test_실패한_케이스도_한_번만_돈다() -> None:
    """성공만 캐시하면 규칙 수만큼 다시 과금됩니다 (APP-367에서 한 케이스가 7번)."""
    calls: list[str] = []
    once: Once[str, str] = Once()

    async def make() -> str:
        calls.append("run")
        raise _BoomError("모델이 터졌다")

    for _ in range(9):
        with pytest.raises(_BoomError):
            await once.run("케이스", make)

    assert len(calls) == 1


async def test_실패한_케이스는_다시_불러도_같은_예외를_올린다() -> None:
    once: Once[str, str] = Once()

    async def make() -> str:
        raise _BoomError("모델이 터졌다")

    with pytest.raises(_BoomError):
        await once.run("케이스", make)

    with pytest.raises(_BoomError, match="모델이 터졌다"):
        await once.run("케이스", make)


async def test_2턴에서_터진_케이스를_두_소비자가_불러도_1턴을_다시_안_돈다() -> None:
    """실패를 안 담으면 두 번째 소비자가 성공한 턴까지 통째로 다시 태웁니다."""
    turns: list[int] = []
    once: Once[str, list[int]] = Once()

    async def make() -> list[int]:
        turns.append(1)
        raise _BoomError("2턴이 터졌다")

    for _ in range(2):
        with pytest.raises(_BoomError):
            await once.run("케이스", make)

    assert turns == [1]


def test_키가_없으면_건너뛰지_않고_실패한다() -> None:
    """조용한 초록이면 아무도 안 도는 것을 도는 줄 압니다."""
    with pytest.raises(pytest.fail.Exception, match=MISSING_KEY[:20]):
        require_api_key("")


def test_키가_있으면_멈추지_않는다() -> None:
    """키가 있는데 멈추면 아무 회차도 못 돕니다. 예외가 나면 이 테스트가 실패합니다."""
    require_api_key("sk-있음")
