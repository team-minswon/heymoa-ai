"""턴 하나의 실행 맥락. 여기 담긴 것은 checkpoint에 남지 않습니다.

**크리덴셜이 이 길로만 흐릅니다.** state는 물론 configurable에 넣어도 checkpoint에
영속화됩니다.

`agent/`가 아니라 여기 있는 것은 그래프도 도구도 이것을 읽기 때문입니다.
"""

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import Field

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AgentContext"]


@dataclass(frozen=True, slots=True)
class AgentContext:
    """턴마다 새로 만듭니다. 여기 있는 값은 모델이 정할 수 없습니다."""

    turn: ChatTurn
    credentials: Annotated[ToolCredentialsDto, Field(exclude=True)]
    sources: ContextSource
    """이 턴 동안 쓰는 조회 창구입니다. 턴이 끝나면 같이 버려집니다."""

    metrics: TurnMetrics
    """이 턴의 계측입니다. 노드가 지표에 닿는 길이 이것뿐입니다.

    그래프는 기동 때 한 번 컴파일되니, 클로저에 담으면 턴끼리 섞입니다.
    """

    reads: asyncio.Semaphore
    """이 턴의 서버·DB 읽기 동시 상한입니다(정책 `max_concurrent_reads`). 조회 창구(`sources`)와 검색 도구가
    같은 자리를 나눠 씁니다. 도구는 `read` 로 감싸고, 창구는 스스로 감쌉니다 — 겹쳐 쥐면 자리가 모자라 멈춥니다.
    """

    executed_tools: set[str] = field(default_factory=set)
    """이 턴에 이미 실행된 도구 호출의 지문입니다.

    checkpoint에 남지 않아야 하고 턴이 끝나면 같이 버려져야 해서 state가 아니라
    여기 있습니다. 판정 범위가 이 턴인 것이 그 자체로 규칙입니다.
    """

    sections: dict[str, str] = field(default_factory=dict)
    """이 턴에 조립한 근거 섹션입니다. 도구 왕복마다 다시 조립하지 않으려고 턴에 한 번 담습니다.

    승인에서 재개하면 조각마다 새 맥락이라 한 번 다시 조립합니다. 첫 조립에서 못 읽은 것
    (승인 지식 조회 실패 같은 것)은 그 턴 안에서 다시 읽지 않습니다.
    """

    references: ChatReferences = field(default_factory=ChatReferences)
    """대화의 번호표입니다. 리트리버와 도구가 번호를 매기고 도구가 되돌립니다.

    객체는 턴마다 새로 만들지만 내용은 대화 단위입니다 -- `orchestrator/model` 이 state 의
    지난 번호를 먼저 깔고 끝에 통째로 다시 씁니다. 안 그러면 이력의 `N1` 이 다른 회의록을
    가리킵니다.
    """

    read_notes: dict[str, str] = field(default_factory=dict)
    """이 턴에 **실제로 근거로 쓴** 노트입니다(`id -> 제목`). `message_end.refs`가 여기서 나옵니다.

    ★ **범위 밖을 넓혀 봤다는 알림도 여기입니다.** 범위는 힌트라 조회 도구가 밖을 안 막고,
    넓힌 것을 조용히 넓히지 않으려면 알릴 자리가 필요한데 **그 자리가 이 목록입니다** --
    범위 밖 노트가 `refs` 에 서는 것이 곧 알림이라 새 프레임을 안 만듭니다 (APP-482).

    컨텍스트에 실린 것과 도구가 읽은 것과 검색이 물어온 것이 모입니다. 모델이 답에 인용했는지는
    **안 봅니다** — 그건 판정이 필요하고, 지금 계약이 답하는 것은 "무엇을 봤나"입니다.
    번호 각주는 다음 단계입니다.
    """

    unfound: list[str] = field(default_factory=list)
    """이번 턴 탐색 보고가 못 찾았고 더 찾을 곳도 없다고 한 하위 질문입니다(`missing` + `exhausted`).

    웹 검색의 문이 이것을 봅니다. 확인됐거나 일부만 확인된 하위 질문은 여기 오지 않습니다.
    """

    web_queries: list[str] = field(default_factory=list)
    """이번 턴에 웹으로 보낸 검색어입니다. 턴당 검색 상한을 셉니다."""

    async def read[T](self, pending: Awaitable[T]) -> T:
        """검색·승인 지식 읽기 하나를 턴의 동시 상한 안에서 기다립니다. 조회 창구 읽기는 감싸지 않습니다."""
        async with self.reads:
            return await pending

    def token(self, provider: str) -> str:
        """그 연동의 단기 토큰입니다. 없으면 빈 문자열입니다.

        도구가 `credentials.values`를 직접 뒤지면 기본값 처리가 도구마다 갈립니다.
        """
        return self.credentials.values.get(provider, "")
