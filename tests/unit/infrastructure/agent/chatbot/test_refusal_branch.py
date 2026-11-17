"""거절 갈래가 무엇을 답하고 무엇을 세나 (APP-365).

병렬 도구 호출을 켜면서 이 갈래가 되돌리는 신호를 갖게 됐습니다. 거절 왕복이 전체 턴의
5%를 넘으면 `parallel_tool_calls`를 `False`로 되돌립니다
(`docs/decisions/2026-08-06-parallel-direct-tool-calls.md`).

**세는 자리가 조용히 비면 그 조건을 영영 못 재고, 되돌릴 때를 놓칩니다.**
"""

from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.branches.refusal import build_branch, refusal_body
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, AgentState
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.rendering.data_tags import NOTICE_TAG
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads

KNOWN = ("transcripts_search", "notes_read")
INSTRUCTION = "이 호출은 실행하지 않았습니다. {중괄호도 그대로}"


async def _instruction() -> str:
    return INSTRUCTION


class _NoSources(ContextSource):
    async def note(self, note_id: str) -> NoteSnapshotDto:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        raise AssertionError("이 테스트는 요약을 읽지 않습니다")

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        raise AssertionError("이 테스트는 화자 현황을 읽지 않습니다")

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 최근 발언을 읽지 않습니다")


def _context() -> AgentContext:
    turn = ChatTurn(
        chat_id="chat-1",
        message="이슈를 찾아 주세요",
        workspace_id="ws-1",
        note_ids=("note-1",),
    )
    return AgentContext(
        turn=turn,
        credentials=ToolCredentialsDto({}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key=turn.chat_id),
        reads=turn_reads(),
    )


def _state(*names: str) -> AgentState:
    last: AnyMessage = (
        AIMessage(
            "",
            tool_calls=[
                {"name": name, "args": {}, "id": f"c{index}"} for index, name in enumerate(names)
            ],
        )
        if names
        else AIMessage("그냥 답입니다")
    )
    return {MESSAGES: [HumanMessage("질문"), last]}


async def _refuse(state: AgentState, context: AgentContext) -> dict[str, Any]:
    node = build_branch(refusal_body(_instruction, KNOWN)).graph
    return dict(await node(state, Runtime(context=context)))


def _answers(result: dict[str, Any]) -> list[ToolMessage]:
    return list(result.get(MESSAGES, []))


async def test_거절_왕복_하나를_한_건으로_센다() -> None:
    """이 값이 안 늘면 되돌리는 조건(5%)의 분자가 영영 0입니다."""
    context = _context()

    await _refuse(_state("notion_create"), context)

    assert context.metrics.refusals == 1


async def test_한_메시지에_호출이_여럿이어도_왕복_하나로_센다() -> None:
    """세는 단위는 도구가 아니라 답을 못 낸 왕복입니다. 호출로 세면 비율이 부풀려집니다."""
    context = _context()

    await _refuse(_state("transcripts_search", "handoff_linear", "notion_create"), context)

    assert context.metrics.refusals == 1


async def test_도구를_안_부른_메시지는_거절로_안_센다() -> None:
    """모델이 그냥 답한 턴까지 세면 되돌릴 이유가 없는데 되돌리게 됩니다."""
    context = _context()

    await _refuse(_state(), context)

    assert context.metrics.refusals == 0


async def test_도구를_안_부른_메시지에는_아무것도_안_붙인다() -> None:
    context = _context()

    assert await _refuse(_state(), context) == {}


async def test_섞인_호출_전부에_답이_붙는다() -> None:
    """하나라도 답이 없으면 다음 모델 호출이 400으로 죽습니다."""
    result = await _refuse(_state("transcripts_search", "handoff_linear"), _context())

    assert [answer.tool_call_id for answer in _answers(result)] == ["c0", "c1"]


async def test_거절한_답은_실패로_표시된다() -> None:
    """성공으로 표시하면 모델이 그것을 도구 결과로 읽고 다음 왕복을 또 씁니다."""
    result = await _refuse(_state("notion_create"), _context())

    assert _answers(result)[0].status == "error"


async def test_거절_문구에_부를_수_있는_이름이_같이_간다() -> None:
    """이름만 틀렸다고 알리면 모델이 다음 왕복에서 또 지어냅니다."""
    result = await _refuse(_state("notion_create"), _context())

    assert "transcripts_search" in str(_answers(result)[0].content)


async def test_거절이_두_번이면_두_건으로_쌓인다() -> None:
    """비율의 분자라 누적이어야 합니다. 덮어쓰면 마지막 한 번만 남습니다."""
    context = _context()

    await _refuse(_state("notion_create"), context)
    await _refuse(_state("slack_post"), context)

    assert context.metrics.refusals == 2


async def test_거절_본문은_프롬프트_본문을_그대로_싣는다() -> None:
    """본문을 `format` 하면 프롬프트의 중괄호가 변수로 읽혀 턴이 죽습니다."""
    result = await _refuse(_state("notion_create"), _context())

    assert str(_answers(result)[0].content).startswith(f"<{NOTICE_TAG}>\n{INSTRUCTION}")
