from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Collection, Mapping
from typing import NamedTuple

__all__ = ["CancelNotice", "TurnStream"]


class CancelNotice(NamedTuple):
    """server 가 취소 키를 세운 뒤 보낸 알림입니다. `cancelled_at_ms` 는 server 시각이고 못 읽으면 `None` 입니다."""

    turn_id: str
    cancelled_at_ms: int | None


class TurnStream(ABC):
    """턴 하나의 프레임이 쌓이는 자리입니다. server 가 읽고 취소 키를 세웁니다."""

    @abstractmethod
    async def append(self, turn_id: str, event: str, data: str) -> bool:
        """엔트리 하나를 쓰고 스트림의 수명을 다시 겁니다. 중지된 턴이면 안 쓰고 거짓입니다.

        확인과 쓰기가 한 왕복입니다. 따로 물으면 조각마다 왕복이 둘이고, 그 사이에 선 중지는 못 봅니다.
        실패는 예외 그대로 올립니다. 삼키면 부르는 쪽이 「썼다」고 믿고 다음 프레임을 씁니다.
        """

    @abstractmethod
    async def cancelled_among(self, turn_ids: Collection[str]) -> Mapping[str, int | None]:
        """주어진 턴 중 server 가 중지한 것을 한 왕복으로 찾습니다. 값은 키를 세운 server 시각(ms)이고
        시각이 아니면 `None` 입니다. 알림을 놓친 턴을 줍는 주기 확인이 씁니다."""

    @abstractmethod
    def cancel_notices(self) -> AsyncGenerator[CancelNotice, None]:
        """취소 알림을 구독해 받는 대로 냅니다. 연결이 끊기면 예외로 끝납니다 — 다시 부르면 다시 구독합니다.

        알림은 at-most-once 입니다. 끊긴 동안의 것은 사라지므로 정본은 취소 키입니다."""
