"""실제 Valkey에서 실행 생존과 오래된 실행의 쓰기 차단을 검증합니다."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

import pytest
import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import CURRENT_TURN_LEASE, TurnLease
from heymoa.application.policies.runtime import TurnHeartbeatPolicy, TurnLockPolicy
from heymoa.domain.exceptions import CapacityError
from heymoa.infrastructure.persistence.valkey.turn_heartbeat import (
    ValkeyTurnHeartbeat,
    heartbeat_key,
)
from heymoa.infrastructure.persistence.valkey.turn_lock import ValkeyTurnLock, lock_key, writer_key
from heymoa.infrastructure.persistence.valkey.turn_stream import ValkeyTurnStream


@pytest.fixture
async def client(valkey_url: str) -> AsyncGenerator[valkey.Redis]:
    made = valkey.Redis.from_url(valkey_url, decode_responses=True)
    yield made
    await made.aclose()


async def _no_checkpoint(lease: TurnLease) -> None:
    """이 테스트는 체크포인트 없이 Valkey 경계를 검증합니다."""


async def test_갱신은_최초_임대기한_뒤에도_동일_실행을_유지합니다(client: valkey.Redis) -> None:
    chat, turn = str(uuid4()), str(uuid4())
    policy = TurnLockPolicy(
        hold_seconds=0.3,
        renew_seconds=0.05,
        wait_seconds=1,
        poll_initial_seconds=0.01,
        poll_max_seconds=0.02,
        turn_timeout_seconds=2,
    )
    async with ValkeyTurnLock(client, policy, claim_fence=_no_checkpoint).hold(chat, turn):
        token = await client.get(lock_key(chat))
        await asyncio.sleep(0.45)
        assert (await client.get(lock_key(chat)), await client.get(writer_key(turn))) == (
            token,
            token,
        )


async def test_소유권을_잃은_실행은_취소되고_새_소유권을_지우지_않습니다(
    client: valkey.Redis,
) -> None:
    chat, turn = str(uuid4()), str(uuid4())
    policy = TurnLockPolicy(
        hold_seconds=0.3,
        renew_seconds=0.05,
        wait_seconds=1,
        poll_initial_seconds=0.01,
        poll_max_seconds=0.02,
        turn_timeout_seconds=2,
    )
    ready = asyncio.Event()
    captured: list[TurnLease] = []

    async def running() -> None:
        async with ValkeyTurnLock(client, policy, claim_fence=_no_checkpoint).hold(chat, turn):
            lease = CURRENT_TURN_LEASE.get()
            assert lease is not None
            captured.append(lease)
            ready.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(running())
    try:
        await ready.wait()
        await client.set(lock_key(chat), "new-owner", px=1000)
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(1):
                await task
        assert (captured[0].lost, await client.get(lock_key(chat))) == (True, "new-owner")
    finally:
        task.cancel()


async def test_같은_턴의_새_실행은_살아있는_heartbeat를_덮어쓰지_않습니다(
    client: valkey.Redis,
) -> None:
    turn = str(uuid4())
    heartbeat = ValkeyTurnHeartbeat(client, TurnHeartbeatPolicy())
    token = await heartbeat.open_execution(turn)
    try:
        with pytest.raises(CapacityError):
            await heartbeat.open_execution(turn)
        assert await client.get(heartbeat_key(turn)) == token
    finally:
        await heartbeat.close_execution(turn, token)


async def test_오래된_실행_정리는_재개된_실행의_heartbeat를_지우지_않습니다(
    client: valkey.Redis,
) -> None:
    turn = str(uuid4())
    heartbeat = ValkeyTurnHeartbeat(client, TurnHeartbeatPolicy())
    old = await heartbeat.open_execution(turn)
    await heartbeat.close_execution(turn, old)
    new = await heartbeat.open_execution(turn)
    try:
        await heartbeat.close_execution(turn, old)
        assert await client.get(heartbeat_key(turn)) == new
    finally:
        await heartbeat.close_execution(turn, new)


async def test_종료_사건_후_느린_정리는_heartbeat_삭제로_취소되지_않습니다(
    client: valkey.Redis,
) -> None:
    turn = str(uuid4())
    heartbeat = ValkeyTurnHeartbeat(
        client, TurnHeartbeatPolicy(ttl_seconds=0.3, renew_seconds=0.05)
    )
    token = await heartbeat.open_execution(turn)
    async with heartbeat.hold_execution(turn, token):
        await heartbeat.close_execution(turn, token)
        await asyncio.sleep(0.15)
        assert await client.exists(heartbeat_key(turn)) == 0


async def test_이전_실행은_새_writer_토큰으로_바뀐_스트림에_추가할_수_없습니다(
    client: valkey.Redis,
) -> None:
    chat, turn = str(uuid4()), str(uuid4())
    lease = TurnLease(chat, turn, "old-owner", asyncio.get_running_loop().time() + 10)
    context = CURRENT_TURN_LEASE.set(lease)
    try:
        await client.set(writer_key(turn), "new-owner", px=1000)
        written = await ValkeyTurnStream(client, ttl_seconds=10, maxlen=100).append(
            turn, "delta", "{}"
        )
        assert written is False
    finally:
        CURRENT_TURN_LEASE.reset(context)


async def test_SIGKILL된_프로세스의_heartbeat와_잠금은_기한_후_회수됩니다(
    client: valkey.Redis, valkey_url: str
) -> None:
    import sys

    chat, turn = str(uuid4()), str(uuid4())
    script = """
import asyncio, sys
import redis.asyncio as valkey
from heymoa.application.policies.runtime import TurnHeartbeatPolicy, TurnLockPolicy
from heymoa.infrastructure.persistence.valkey.turn_heartbeat import ValkeyTurnHeartbeat
from heymoa.infrastructure.persistence.valkey.turn_lock import ValkeyTurnLock
async def no_checkpoint(lease): pass
async def main():
    client = valkey.Redis.from_url(sys.argv[1], decode_responses=True)
    heartbeat = ValkeyTurnHeartbeat(client, TurnHeartbeatPolicy(ttl_seconds=0.3, renew_seconds=0.05))
    policy = TurnLockPolicy(hold_seconds=0.3, renew_seconds=0.05, wait_seconds=1,
                           poll_initial_seconds=0.01, poll_max_seconds=0.02, turn_timeout_seconds=2)
    token = await heartbeat.open_execution(sys.argv[3])
    async with heartbeat.hold_execution(sys.argv[3], token):
        async with ValkeyTurnLock(client, policy, claim_fence=no_checkpoint).hold(sys.argv[2], sys.argv[3]):
            print('ready', flush=True)
            await asyncio.Event().wait()
asyncio.run(main())
"""
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        valkey_url,
        chat,
        turn,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert child.stdout is not None
        async with asyncio.timeout(5):
            line = await child.stdout.readline()
        if line != b"ready\n":
            pytest.fail("격리 실행이 잠금과 heartbeat를 등록하지 못했습니다")
        child.kill()
        await child.wait()
        async with asyncio.timeout(2):
            while await client.exists(lock_key(chat), writer_key(turn), heartbeat_key(turn)):  # noqa: ASYNC110 — Valkey TTL 만료에는 로컬 이벤트가 없습니다.
                await asyncio.sleep(0.02)
        heartbeat = ValkeyTurnHeartbeat(client, TurnHeartbeatPolicy())
        next_token = await heartbeat.open_execution(turn)
        policy = TurnLockPolicy(
            hold_seconds=3,
            renew_seconds=0.5,
            wait_seconds=1,
            poll_initial_seconds=0.01,
            poll_max_seconds=0.02,
            turn_timeout_seconds=5,
        )
        try:
            async with ValkeyTurnLock(client, policy, claim_fence=_no_checkpoint).hold(chat, turn):
                assert (
                    await client.get(heartbeat_key(turn)),
                    await client.exists(lock_key(chat), writer_key(turn)),
                ) == (next_token, 2)
        finally:
            await heartbeat.close_execution(turn, next_token)
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_SET이_적용된_뒤_응답이_멈춰도_수락은_실패하고_생존키를_정리합니다(
    client: valkey.Redis,
) -> None:
    from heymoa.domain.exceptions import DrainingError

    class DelayedReply:
        async def set(self, *args: Any, **kwargs: Any) -> Any:
            await client.set(*args, **kwargs)
            await asyncio.Event().wait()

        async def eval(self, *args: Any, **kwargs: Any) -> Any:
            return await client.eval(*args, **kwargs)

    turn = str(uuid4())
    heartbeat = ValkeyTurnHeartbeat(
        DelayedReply(),  # type: ignore[arg-type]  # 실제 SET 뒤 응답 유실만 재현합니다.
        TurnHeartbeatPolicy(accept_seconds=0.03, cleanup_seconds=0.1),
    )
    async with asyncio.timeout(0.5):
        with pytest.raises(DrainingError):
            await heartbeat.open_execution(turn)
    assert await client.exists(heartbeat_key(turn)) == 0


async def test_heartbeat를_잃으면_실행과_쓰기_임대가_함께_중단됩니다(client: valkey.Redis) -> None:
    from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION

    chat, turn = str(uuid4()), str(uuid4())
    heartbeat = ValkeyTurnHeartbeat(
        client, TurnHeartbeatPolicy(ttl_seconds=0.3, renew_seconds=0.05)
    )
    policy = TurnLockPolicy(
        hold_seconds=0.6,
        renew_seconds=0.1,
        wait_seconds=1,
        poll_initial_seconds=0.01,
        poll_max_seconds=0.02,
        turn_timeout_seconds=2,
    )
    token = await heartbeat.open_execution(turn)
    ready = asyncio.Event()
    states: list[Any] = []

    async def running() -> None:
        async with heartbeat.hold_execution(turn, token):
            async with ValkeyTurnLock(client, policy, claim_fence=_no_checkpoint).hold(chat, turn):
                states.extend([CURRENT_TURN_EXECUTION.get(), CURRENT_TURN_LEASE.get()])
                ready.set()
                await asyncio.Event().wait()

    task = asyncio.create_task(running())
    try:
        await ready.wait()
        await client.set(heartbeat_key(turn), "new-execution", px=1000)
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(1):
                await task
        assert (states[0].lost, states[1].lost, await client.get(heartbeat_key(turn))) == (
            True,
            True,
            "new-execution",
        )
    finally:
        task.cancel()
