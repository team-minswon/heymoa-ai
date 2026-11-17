"""턴 하나의 실행 맥락입니다. 여기 담긴 것은 checkpoint 에 남지 않습니다."""

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import Field

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AgentContext"]


@dataclass(frozen=True, slots=True)
class AgentContext:
    """턴마다 새로 만드는 실행 맥락입니다. 여기 있는 값은 모델이 정할 수 없습니다."""

    turn: ChatTurn
    credentials: Annotated[ToolCredentialsDto, Field(exclude=True)]
    sources: ContextSource
    """이 턴 동안 쓰는 조회 창구입니다."""

    metrics: TurnMetrics
    """이 턴의 계측입니다."""

    reads: asyncio.Semaphore
    """이 턴의 서버 · DB 읽기 동시 상한입니다. 검색 도구는 `read` 로 감싸고, 조회 창구(`sources`)는 스스로 감쌉니다."""

    executed_tools: set[str] = field(default_factory=set)
    """이 턴에 이미 실행한 도구 호출의 지문입니다."""

    sections: dict[str, str] = field(default_factory=dict)
    """이 턴에 조립한 근거 섹션입니다."""

    references: ChatReferences = field(default_factory=ChatReferences)
    """대화의 번호표입니다. 리트리버와 도구가 번호를 매기고 도구가 되돌립니다."""

    read_notes: dict[str, str] = field(default_factory=dict)
    """이 턴에 근거로 쓴 노트(`id -> 제목`)입니다. `message_end.refs` 가 여기서 나옵니다."""

    unfound: list[str] = field(default_factory=list)
    """이번 턴 탐색 보고가 못 찾았고 더 찾을 곳도 없다고 한 하위 질문입니다(`missing` + `exhausted`)."""

    web_queries: list[str] = field(default_factory=list)
    """이번 턴에 웹으로 보낸 검색어입니다. 턴당 검색 상한을 셉니다."""

    async def read[T](self, pending: Awaitable[T]) -> T:
        """검색 · 승인 지식 읽기 하나를 턴의 동시 상한 안에서 기다립니다."""
        async with self.reads:
            return await pending

    def token(self, provider: str) -> str:
        """그 연동의 단기 토큰을 돌려줍니다. 없으면 빈 문자열입니다."""
        return self.credentials.values.get(provider, "")
