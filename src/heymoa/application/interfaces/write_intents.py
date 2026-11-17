"""바깥에 쓰기 전에 그 쓰기를 한 번만 보내도록 표시하는 port 입니다."""

from typing import Protocol

__all__ = ["WriteIntents"]


class WriteIntents(Protocol):
    async def claim(self, key: str) -> bool:
        """`key` 의 쓰기를 처음 보내는지 표시합니다.

        Args:
            key: 같은 쓰기를 가리키는 키입니다. 승인 id 처럼 재실행에도 같은 값이어야 합니다.

        Returns:
            처음이면 True 입니다. 이미 표시돼 있으면 False 이고, 그 쓰기는 보내지 않습니다.
        """
        ...
