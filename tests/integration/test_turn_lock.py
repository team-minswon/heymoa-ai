"""채팅 턴 잠금. 같은 채팅은 한 턴씩 돌고, 인스턴스가 여럿이어도 동작하는가.

승인 재개는 다른 태스크가 받을 수 있어서 프로세스 안 자물쇠로는 부족합니다.
"""

import asyncio
from collections.abc import AsyncGenerator

import pytest
import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import TurnLease
from heymoa.application.policies.runtime import TurnLockPolicy
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.persistence.valkey.turn_lock import ValkeyTurnLock, lock_key

CHAT_ID = "0K9GVJT2C4Q2A"
OTHER_CHAT = "0OTHERCHAT001"
TURN_ID = "0TURN00000001"

FAST = TurnLockPolicy(
    renew_seconds=1,
    hold_seconds=5,
    wait_seconds=3,
    poll_initial_seconds=0.02,
    poll_max_seconds=0.1,
    turn_timeout_seconds=4,
)
"""테스트 시간 안에 기다림과 기한이 끝나게 줄인 값입니다."""


async def _no_checkpoint(lease: TurnLease) -> None:
    """잠금만 검증하는 호출은 체크포인트 저장소를 사용하지 않습니다."""


@pytest.fixture
async def client(valkey_url: str) -> AsyncGenerator[valkey.Redis]:
    made = valkey.Redis.from_url(valkey_url, decode_responses=True)
    await made.delete(lock_key(CHAT_ID), lock_key(OTHER_CHAT))
    yield made
    await made.aclose()


async def test_같은_채팅의_둘째_턴은_앞_턴이_끝난_뒤_돈다(client: valkey.Redis) -> None:
    """거절이 아니라 차례를 기다립니다. 거절하면 사용자가 보낸 메시지 하나가 조용히 사라집니다."""
    lock = ValkeyTurnLock(client, FAST, claim_fence=_no_checkpoint)
    order: list[str] = []

    async def hold(name: str, seconds: float) -> None:
        async with lock.hold(CHAT_ID, name):
            order.append(f"start:{name}")
            await asyncio.sleep(seconds)
            order.append(f"end:{name}")

    first = asyncio.create_task(hold("첫째", 0.2))
    await asyncio.sleep(0.05)
    second = asyncio.create_task(hold("둘째", 0.0))
    await asyncio.gather(first, second)

    assert order == ["start:첫째", "end:첫째", "start:둘째", "end:둘째"]


async def test_다른_채팅은_서로_안_기다린다(client: valkey.Redis) -> None:
    lock = ValkeyTurnLock(client, FAST, claim_fence=_no_checkpoint)

    async with lock.hold(CHAT_ID, TURN_ID):
        async with asyncio.timeout(0.5):
            async with lock.hold(OTHER_CHAT, TURN_ID):
                pass


async def test_앞_턴이_기한_안에_안_끝나면_이_턴이_실패한다(client: valkey.Redis) -> None:
    impatient = ValkeyTurnLock(
        client, FAST.model_copy(update={"wait_seconds": 0.2}), claim_fence=_no_checkpoint
    )

    async with ValkeyTurnLock(client, FAST, claim_fence=_no_checkpoint).hold(CHAT_ID, "앞"):
        with pytest.raises(DomainError):
            async with impatient.hold(CHAT_ID, "뒤"):
                pass


async def test_주인이_놓지_못한_잠금은_기한이_지나면_다음_턴이_잡는다(client: valkey.Redis) -> None:
    """프로세스가 턴 도중 죽은 판입니다. 놓는 명령이 없었어도 기한 뒤에는 대화가 이어집니다."""
    await client.set(lock_key(CHAT_ID), "dead", px=100)

    async with asyncio.timeout(1):
        async with ValkeyTurnLock(client, FAST, claim_fence=_no_checkpoint).hold(CHAT_ID, TURN_ID):
            pass


async def test_남이_잡은_잠금은_놓지_않는다(client: valkey.Redis) -> None:
    """기한이 지나 다음 턴이 가져간 뒤 앞 턴이 끝나도, 다음 턴의 잠금은 그대로 남습니다."""
    short = FAST.model_copy(update={"hold_seconds": 0.1})

    async with ValkeyTurnLock(client, short, claim_fence=_no_checkpoint).hold(CHAT_ID, "앞"):
        await asyncio.sleep(0.2)
        await client.set(lock_key(CHAT_ID), "next", px=5000)

    assert await client.get(lock_key(CHAT_ID)) == "next"


async def test_취소된_턴도_잠금을_놓는다(client: valkey.Redis) -> None:
    entered = asyncio.Event()

    async def turn() -> None:
        async with ValkeyTurnLock(client, FAST, claim_fence=_no_checkpoint).hold(CHAT_ID, TURN_ID):
            entered.set()
            await asyncio.sleep(10)

    running = asyncio.create_task(turn())
    await entered.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert await client.exists(lock_key(CHAT_ID)) == 0
