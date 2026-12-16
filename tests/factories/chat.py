"""채팅 턴과 맥락. 도메인부터 도구까지 같이 씁니다."""

import asyncio

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.chat.note_state import NoteState
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.turn_context import AgentContext

__all__ = [
    "CHAT_ID",
    "NOTE_ID",
    "PROJECT_ID",
    "WORKSPACE_ID",
    "context",
    "credentials",
    "token_for",
    "turn",
    "turn_reads",
]

CHAT_ID = "0K9GVJT2C4Q2A"
"""**13자 TSID입니다.** server가 실제로 보내는 값이라 UUID로 두면 첫 요청에서 파싱이 터집니다."""

NOTE_ID = "01JKLMNOPQRST"
PROJECT_ID = "01JPROJECT001"
WORKSPACE_ID = "01JWORKSPACE1"


def turn(
    *,
    chat_id: str = CHAT_ID,
    message: str = "지난주 배포 얘기 정리해 줘",
    note_ids: tuple[str, ...] = (),
    project_ids: tuple[str, ...] = (),
    note_states: tuple[NoteState, ...] = (),
) -> ChatTurn:
    """성립하는 턴입니다. 안 성립하는 것은 도메인 테스트가 직접 만듭니다.

    기본이 **범위 없음**입니다 — 워크스페이스 전체가 범위인 것이 가장 흔한 모양이고,
    범위를 보는 테스트가 명시적으로 붙입니다.
    """
    return ChatTurn(
        chat_id=chat_id,
        message=message,
        workspace_id=WORKSPACE_ID,
        note_ids=note_ids,
        project_ids=project_ids,
        note_states=note_states,
    )


def token_for(provider: str) -> str:
    """그 연동의 자리표시자 토큰입니다. 값 자체는 아무 의미가 없습니다."""
    return f"{provider}-token"


def credentials(*providers: str) -> ToolCredentialsDto:
    return ToolCredentialsDto({name: token_for(name) for name in providers})


def turn_reads() -> asyncio.Semaphore:
    """배포 정책과 같은 턴 읽기 동시 상한입니다."""
    return asyncio.Semaphore(load_policies().chat.limits.max_concurrent_reads)


def context(*providers: str, run_key: str = "t", **turn_kwargs: object) -> AgentContext:
    """턴 하나의 실행 맥락입니다. 조회 창구는 안 씁니다 — 필요하면 테스트가 갈아끼웁니다."""
    return AgentContext(
        turn=turn(**turn_kwargs),  # type: ignore[arg-type]
        credentials=credentials(*providers),
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key=run_key),
        reads=turn_reads(),
    )
