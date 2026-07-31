from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = ["ApprovalGate", "ApprovalSession"]


class ApprovalSession(ABC):
    @abstractmethod
    async def expect(self, approval_id: str) -> None:
        """**알리기 전에** 부릅니다. 뒤에 부르면 먼저 도착한 승인이 갈 곳을 잃습니다."""

    @abstractmethod
    async def wait(self, approval_id: str) -> ApprovalDecision:
        """답이 올 때까지 기다립니다. 얼마나 기다릴지는 부르는 쪽이 정합니다.

        **기다리다 취소되면 그 자리를 치웁니다.** 안 치우면 시간이 지나 거절로 넘어간
        뒤에 도착한 승인이 성공합니다.
        """


class ApprovalGate(ABC):
    """기다리는 쪽과 깨우는 쪽이 다른 요청입니다."""

    @abstractmethod
    def session(self, chat_id: str) -> AbstractAsyncContextManager[ApprovalSession]:
        """빠져나가면 이 턴이 잡은 자리를 전부 치웁니다."""

    @abstractmethod
    async def resolve(self, chat_id: str, approval_id: str, decision: ApprovalDecision) -> bool:
        """기다리던 자리가 없으면 `False`입니다."""
