from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Collection, Mapping
from typing import NamedTuple

__all__ = ["CancelNotice", "TurnStream"]


class CancelNotice(NamedTuple):
    """server 가 취소 키를 세운 뒤 보낸 알림입니다. `cancelled_at_ms` 는 server 시각이고, 읽지 못하면 `None` 입니다."""

    turn_id: str
    cancelled_at_ms: int | None


class TurnStream(ABC):
    """턴 하나의 프레임을 쌓는 스트림입니다. server 가 읽고 취소 키를 세웁니다."""

    @abstractmethod
    async def append(self, turn_id: str, event: str, data: str) -> bool:
        """엔트리 하나를 쓰고 스트림의 수명을 다시 겁니다. 중지 확인과 쓰기를 한 왕복에 합니다.

        실패는 삼키지 않고 그대로 올립니다.

        Returns:
            중지된 턴이면 쓰지 않고 False 입니다.
        """

    @abstractmethod
    async def cancelled_among(self, turn_ids: Collection[str]) -> Mapping[str, int | None]:
        """주어진 턴 가운데 server 가 중지한 턴을 한 왕복으로 찾습니다.

        Returns:
            턴 id 별로 취소 키를 세운 server 시각(ms)입니다. 시각으로 읽히지 않으면 `None` 입니다.
        """

    @abstractmethod
    def cancel_notices(self) -> AsyncGenerator[CancelNotice, None]:
        """취소 알림을 구독해 받는 대로 냅니다. 연결이 끊기면 예외로 끝나고, 다시 부르면 다시 구독합니다.

        알림은 at-most-once 입니다. 끊긴 동안의 알림은 사라지므로 정본은 취소 키입니다.
        """
