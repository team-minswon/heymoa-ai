"""채팅 턴 잠금. 채팅마다 Valkey 키 하나에 잡은 턴의 토큰을 기한과 함께 둡니다.

턴 스트림이 이미 쓰는 Valkey 라 채팅 턴은 잠금 때문에 DB 연결을 쓰지 않습니다. 토큰이 일치하는 동안 기한을 갱신합니다. 프로세스가 죽어 갱신이 멈춘 잠금은 기한이 풉니다.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

import anyio
import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION, CURRENT_TURN_LEASE, TurnLease
from heymoa.application.interfaces.locking import TurnLock
from heymoa.application.policies.runtime import TurnLockPolicy
from heymoa.domain.exceptions import DomainError

__all__ = ["BUSY", "ValkeyTurnLock", "lock_key"]

logger = logging.getLogger(__name__)

_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
)
_CLAIM_WRITER = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[2], ARGV[1], 'PX', ARGV[2])
return 1
"""
_RENEW = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
if redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
redis.call('PEXPIRE', KEYS[1], ARGV[2])
redis.call('PEXPIRE', KEYS[2], ARGV[2])
return 1
"""
"""토큰이 같을 때만 지웁니다. 기한이 지나 다음 턴이 가져간 잠금을 앞 턴이 지우지 않게 합니다."""

BUSY = "앞 메시지의 답이 아직 끝나지 않았습니다. 잠시 뒤 다시 보내 주세요."


def lock_key(chat_id: str) -> str:
    return f"heymoa:chat-turn:{chat_id}"


def writer_key(turn_id: str) -> str:
    return f"heymoa:turn:{turn_id}:writer"


class ValkeyTurnLock(TurnLock):
    """같은 채팅의 턴을 한 번에 하나만 돌립니다. 다음 턴은 앞 턴이 놓을 때까지 기다립니다.

    기다리는 턴이 여럿이면 먼저 온 순서를 지키지 않습니다. 한 채팅에 세 메시지가 겹치는 일이
    드물어서입니다.
    """

    def __init__(
        self,
        client: valkey.Redis,
        policy: TurnLockPolicy,
        claim_fence: Callable[[TurnLease], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._policy = policy
        self._claim_fence = claim_fence

    @asynccontextmanager
    async def hold(self, chat_id: str, turn_id: str) -> AsyncGenerator[None]:
        token = uuid4().hex
        claimed_at = time.monotonic()
        renewal: asyncio.Task[None] | None = None
        context_token = None
        try:
            claimed_at = await self._claim(chat_id, turn_id, token)
            lease = TurnLease(chat_id, turn_id, token, claimed_at + self._policy.hold_seconds)
            keys = [lock_key(chat_id), writer_key(turn_id)]
            if not await self._client.eval(
                _CLAIM_WRITER, 2, *keys, token, round(self._policy.hold_seconds * 1000)
            ):
                raise DomainError("채팅 잠금을 확인하지 못했습니다")
            context_token = CURRENT_TURN_LEASE.set(lease)
            if execution := CURRENT_TURN_EXECUTION.get():
                execution.lease = lease
            owner = asyncio.current_task()
            if owner is None:
                raise RuntimeError("채팅 실행 태스크가 없습니다")
            renewal = asyncio.create_task(self._renew(lease, owner))
            if self._claim_fence is not None:
                await self._claim_fence(lease)
            yield
        finally:
            if context_token is not None:
                lease.closed = True
            if renewal is not None:
                renewal.cancel()
                with suppress(asyncio.CancelledError):
                    await renewal
            if context_token is not None:
                CURRENT_TURN_LEASE.reset(context_token)
            await self._release(chat_id, turn_id, token, claimed_at)

    async def _renew(self, lease: TurnLease, owner: asyncio.Task[object]) -> None:
        while True:
            await asyncio.sleep(self._policy.renew_seconds)
            started = time.monotonic()
            try:
                renewed = await self._client.eval(
                    _RENEW,
                    2,
                    lock_key(lease.chat_id),
                    writer_key(lease.turn_id),
                    lease.token,
                    round(self._policy.hold_seconds * 1000),
                )
            except Exception as error:
                logger.warning(
                    "채팅 잠금 갱신 실패: chat_id=%s turn_id=%s error_type=%s",
                    lease.chat_id,
                    lease.turn_id,
                    type(error).__name__,
                )
                renewed = False
            if not renewed:
                lease.lost = True
                logger.warning(
                    "채팅 잠금 상실로 실행을 취소합니다: chat_id=%s turn_id=%s",
                    lease.chat_id,
                    lease.turn_id,
                )
                if not owner.cancelling():
                    owner.cancel()
                return
            lease.valid_until = started + self._policy.hold_seconds

    async def _claim(self, chat_id: str, turn_id: str, token: str) -> float:
        """잡을 때까지 간격을 늘려 가며 다시 해 봅니다. 기한을 넘기면 이 턴이 실패합니다."""
        started = time.monotonic()
        deadline = started + self._policy.wait_seconds
        interval = self._policy.poll_initial_seconds
        hold_ms = round(self._policy.hold_seconds * 1000)
        waiting = False
        while True:
            requested_at = time.monotonic()
            if await self._client.set(lock_key(chat_id), token, nx=True, px=hold_ms):
                break
            if not waiting:
                logger.info("앞 턴이 끝나길 기다립니다: chat_id=%s turn_id=%s", chat_id, turn_id)
                waiting = True
            if time.monotonic() + interval > deadline:
                logger.warning(
                    "앞 턴이 기한 안에 끝나지 않아 이 턴을 접습니다: chat_id=%s turn_id=%s "
                    "waited_ms=%d",
                    chat_id,
                    turn_id,
                    (time.monotonic() - started) * 1000,
                )
                raise DomainError(BUSY)
            await asyncio.sleep(interval)
            interval = min(interval * 2, self._policy.poll_max_seconds)
        logger.info(
            "채팅 턴 잠금을 잡았습니다: chat_id=%s turn_id=%s token=%s waited_ms=%d",
            chat_id,
            turn_id,
            token,
            (time.monotonic() - started) * 1000,
        )
        return requested_at

    async def _release(self, chat_id: str, turn_id: str, token: str, claimed_at: float) -> None:
        """취소 중에도 놓습니다. 못 놓으면 기한이 풉니다. 명령 상한은 클라이언트의 소켓 상한입니다."""
        with anyio.CancelScope(shield=True):
            try:
                released = await self._client.eval(_RELEASE, 1, lock_key(chat_id), token)
            except Exception as error:  # noqa: BLE001 — 기한이 풀어 줍니다
                logger.warning(
                    "채팅 턴 잠금을 놓지 못해 기한에 맡깁니다: chat_id=%s turn_id=%s token=%s "
                    "error_type=%s",
                    chat_id,
                    turn_id,
                    token,
                    type(error).__name__,
                )
                return
        if released:
            logger.info(
                "채팅 턴 잠금을 놓았습니다: chat_id=%s turn_id=%s token=%s held_ms=%d",
                chat_id,
                turn_id,
                token,
                (time.monotonic() - claimed_at) * 1000,
            )
