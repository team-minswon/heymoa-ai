"""동시 실행 상한이 커넥션 풀 안에 머무는가.

**설정만 보면 안 걸립니다.** 서비스는 받은 값을 그대로 쓰고, 자르는 것은 조립입니다.
자르기가 빠지면 회의들이 풀을 다 먹고 원장 쓰기가 커넥션을 기다리는데, 그 쓰기가 끝나야
lock 이 풀려서 실시간·채팅·분석이 함께 멈춥니다.
"""

from heymoa.infrastructure.container.lanes import SAFE_LIVE_CONCURRENCY, _live_concurrency
from heymoa.infrastructure.persistence.engine import POOL_CAPACITY


def test_풀_안에_들면_설정값을_그대로_씁니다() -> None:
    assert _live_concurrency(SAFE_LIVE_CONCURRENCY) == SAFE_LIVE_CONCURRENCY


def test_풀보다_큰_설정은_잘립니다() -> None:
    assert _live_concurrency(POOL_CAPACITY * 10) == SAFE_LIVE_CONCURRENCY


def test_상한은_회의당_두_커넥션을_써도_풀을_안_넘습니다() -> None:
    """회의 하나가 lock 하나와 원장 쓰기 하나를 씁니다."""
    assert SAFE_LIVE_CONCURRENCY * 2 < POOL_CAPACITY
