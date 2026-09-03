from abc import ABC, abstractmethod

__all__ = ["TurnStream"]


class TurnStream(ABC):
    """턴 하나의 프레임이 쌓이는 자리입니다. server 가 읽고 취소 키를 세웁니다."""

    @abstractmethod
    async def append(self, turn_id: str, event: str, data: str) -> None:
        """엔트리 하나를 쓰고 스트림의 수명을 다시 겁니다. 한 왕복입니다.

        실패는 예외 그대로 올립니다. 삼키면 부르는 쪽이 「썼다」고 믿고 다음 프레임을
        씁니다.
        """

    @abstractmethod
    async def is_cancelled(self, turn_id: str) -> bool:
        """server 가 이 턴을 중지했나. 프레임을 쓰기 전마다 봅니다."""
