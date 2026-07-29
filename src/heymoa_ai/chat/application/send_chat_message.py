"""한 턴을 돌립니다. 하는 일은 잠금 하나뿐입니다.

**같은 `chatId`로 두 실행이 동시에 돌면 checkpoint를 같이 써서 대화가 뒤섞입니다.**
공유 챗봇에는 heymoa-server의 입력 잠금이 있지만 개인 챗봇에는 없습니다.

ponytail: 승인 대기도 이 락 안에 들어갑니다. 공유 회의에서 A가 승인 카드를 방치하면
B는 `approval_timeout_seconds`만큼 아무 이벤트도 못 받습니다. 락을 푸는 게 더 위험해서
(같은 checkpoint에 두 실행이 겹칩니다) 타임아웃을 짧게 두는 것으로 완화합니다
"""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator

from heymoa_ai.chat.domain.entities import ChatTurn, ChatTurnEvent
from heymoa_ai.chat.domain.ports import ChatAgent

__all__ = ["SendChatMessage"]


class SendChatMessage:
    def __init__(self, agent: ChatAgent) -> None:
        self._agent = agent
        # ponytail: 단일 인스턴스 전제이고, chatId마다 Lock이 하나씩 쌓여 안 지워집니다.
        # 프로세스 수명 동안의 채팅 수만큼입니다 — 인스턴스가 늘거나 이 수가 커지면
        # Redis 잠금으로 올리면서 같이 해결됩니다.
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def __call__(self, turn: ChatTurn) -> AsyncIterator[ChatTurnEvent]:
        async with self._locks[turn.chat_id]:
            async for event in self._agent.stream(turn):
                yield event
