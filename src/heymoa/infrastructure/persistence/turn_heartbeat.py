"""진행 사건과 독립인 실행 생존 기록입니다. 종료·재개는 실행 토큰으로 구분합니다."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION, TurnExecution
from heymoa.application.policies.runtime import TurnHeartbeatPolicy
from heymoa.domain.exceptions import CapacityError, DrainingError

__all__ = ["ValkeyTurnHeartbeat", "heartbeat_key"]

logger = logging.getLogger(__name__)
_RENEW = "if redis.call('GET',KEYS[1]) ~= ARGV[1] then return 0 end return redis.call('PEXPIRE',KEYS[1],ARGV[2])"
_CLOSE = (
    "if redis.call('GET',KEYS[1]) ~= ARGV[1] then return 0 end return redis.call('DEL',KEYS[1])"
)


def heartbeat_key(turn_id: str) -> str:
    return f"heymoa:turn:{turn_id}:heartbeat"


class ValkeyTurnHeartbeat:
    def __init__(self, client: valkey.Redis, policy: TurnHeartbeatPolicy) -> None:
        self._client = client
        self._policy = policy

    async def open_execution(self, turn_id: str) -> str:
        token = str(uuid4())
        try:
            async with asyncio.timeout(self._policy.accept_seconds):
                claimed = await self._client.set(
                    heartbeat_key(turn_id),
                    token,
                    nx=True,
                    px=round(self._policy.ttl_seconds * 1000),
                )
        except BaseException as error:
            # SET이 반영된 뒤 응답만 늦었을 수 있습니다. 수락 예산 안에서 자기 토큰만 거둡니다.
            cleanup = asyncio.create_task(self.close_execution(turn_id, token))
            try:
                await asyncio.wait({cleanup}, timeout=self._policy.cleanup_seconds)
            finally:
                if not cleanup.done():
                    cleanup.cancel()
            if isinstance(error, Exception):
                raise DrainingError(
                    "실행 생존 기록을 확인하지 못해 새 턴을 받지 않습니다"
                ) from error
            raise
        if not claimed:
            raise CapacityError(round(self._policy.renew_seconds))
        return token

    @asynccontextmanager
    async def hold_execution(self, turn_id: str, token: str) -> AsyncGenerator[None]:
        execution = TurnExecution(token)
        context = CURRENT_TURN_EXECUTION.set(execution)
        owner = asyncio.current_task()
        if owner is None:
            raise RuntimeError("채팅 실행 태스크가 없습니다")
        renewal = asyncio.create_task(self._renew(turn_id, execution, owner))
        try:
            yield
        finally:
            renewal.cancel()
            with suppress(asyncio.CancelledError):
                await renewal
            CURRENT_TURN_EXECUTION.reset(context)
            await self.close_execution(turn_id, token)

    async def close_execution(self, turn_id: str, token: str) -> None:
        execution = CURRENT_TURN_EXECUTION.get()
        if execution is not None and execution.token == token:
            execution.heartbeat_closed = True
        try:
            await self._client.eval(_CLOSE, 1, heartbeat_key(turn_id), token)
        except Exception as error:
            logger.warning(
                "실행 heartbeat 정리 실패: turn_id=%s error_type=%s", turn_id, type(error).__name__
            )

    async def _renew(
        self, turn_id: str, execution: TurnExecution, owner: asyncio.Task[object]
    ) -> None:
        while True:
            await asyncio.sleep(self._policy.renew_seconds)
            if execution.heartbeat_closed:
                return
            try:
                renewed = await self._client.eval(
                    _RENEW,
                    1,
                    heartbeat_key(turn_id),
                    execution.token,
                    round(self._policy.ttl_seconds * 1000),
                )
            except Exception as error:
                logger.warning(
                    "실행 heartbeat 갱신 실패: turn_id=%s error_type=%s",
                    turn_id,
                    type(error).__name__,
                )
                renewed = False
            if execution.heartbeat_closed:
                return
            if not renewed:
                execution.lost = True
                if execution.lease is not None:
                    execution.lease.lost = True
                if not owner.cancelling():
                    owner.cancel()
                return
