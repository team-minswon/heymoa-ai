from abc import ABC, abstractmethod

__all__ = ["TurnStream"]


class TurnStream(ABC):
    """턴 하나의 프레임이 쌓이는 자리입니다. server 가 읽고 취소 키를 세웁니다."""

    @abstractmethod
    async def append(self, turn_id: str, event: str, data: str) -> bool:
        """엔트리 하나를 쓰고 스트림의 수명을 다시 겁니다. 중지된 턴이면 안 쓰고 거짓입니다.

        확인과 쓰기가 한 왕복입니다. 따로 물으면 조각마다 왕복이 둘이고, 그 사이에 선 중지는 못 봅니다.
        실패는 예외 그대로 올립니다. 삼키면 부르는 쪽이 「썼다」고 믿고 다음 프레임을 씁니다.
        """

    @abstractmethod
    async def is_cancelled(self, turn_id: str) -> bool:
        """server 가 이 턴을 중지했나. 사건이 안 오는 동안(모델 대기)의 감시가 봅니다."""
