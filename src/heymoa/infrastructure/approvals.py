import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from heymoa.application.interfaces.approval import ApprovalGate, ApprovalSession
from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = ["InMemoryApprovalGate"]


class InMemoryApprovalGate(ApprovalGate):
    def __init__(self) -> None:
        self._waiting: dict[tuple[str, str], asyncio.Future[ApprovalDecision]] = {}

    @asynccontextmanager
    async def session(self, chat_id: str) -> AsyncGenerator[ApprovalSession]:
        session = _Session(chat_id, self._waiting)
        try:
            yield session
        finally:
            session.close()

    async def resolve(
        self,
        chat_id: str,
        approval_id: str,
        decision: ApprovalDecision,
    ) -> bool:
        future = self._waiting.get((chat_id, approval_id))
        if future is None or future.done():
            return False
        future.set_result(decision)
        return True


class _Session(ApprovalSession):
    def __init__(
        self,
        chat_id: str,
        waiting: dict[tuple[str, str], asyncio.Future[ApprovalDecision]],
    ) -> None:
        self._chat_id = chat_id
        self._waiting = waiting
        self._expected: set[str] = set()

    async def expect(self, approval_id: str) -> None:
        key = (self._chat_id, approval_id)
        if key in self._waiting:
            raise ValueError("이미 기다리는 승인입니다")
        self._waiting[key] = asyncio.get_running_loop().create_future()
        self._expected.add(approval_id)

    async def wait(self, approval_id: str) -> ApprovalDecision:
        key = (self._chat_id, approval_id)
        future = self._waiting[key]
        try:
            return await future
        finally:
            self._waiting.pop(key, None)
            self._expected.discard(approval_id)

    def close(self) -> None:
        for approval_id in self._expected:
            future = self._waiting.pop((self._chat_id, approval_id), None)
            if future is not None and not future.done():
                future.cancel()
        self._expected.clear()
