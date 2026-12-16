"""한 응답의 호출들을 순서대로 실행하고, 각각의 결과와 실패를 보존하는 검사입니다."""

import asyncio
import logging
from typing import Any

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.graph import END, START, StateGraph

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
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import build_branch
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.agent.chatbot.tool_output import UNAVAILABLE
from heymoa.infrastructure.observability import CHAT, TOOL, TurnMetrics
from heymoa.infrastructure.rendering.data_tags import fence, notice
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING

ALREADY = "같은 조회를 이미 했습니다"
BROKEN = "터지는 도구입니다"
GONE = "노트를 가져오지 못했습니다"
DOWN = "검색이 잠시 멈췄습니다"


def _tools(runs: list[str]) -> list[BaseTool]:
    """읽기 도구와 실패하는 도구 셋입니다. 부른 것을 `runs`에 남깁니다."""

    @tool("read", response_format="content_and_artifact")
    async def read(note_id: str) -> tuple[str, ToolResult]:
        """노트를 읽습니다. 형제 호출이 끼어들 수 있게 한 번 양보합니다."""
        await asyncio.sleep(0)
        runs.append(note_id)
        return succeeded_with(f"{note_id} 본문")

    @tool("down", response_format="content_and_artifact")
    async def down(note_id: str) -> tuple[str, ToolResult]:
        """실패를 결과로 돌려줍니다."""
        runs.append(note_id)
        return failed_with(DOWN)

    @tool("gone", response_format="content_and_artifact")
    async def gone(note_id: str) -> tuple[str, ToolResult]:
        """바깥이 낸 실패를 예외로 올립니다. 서버가 5xx를 낼 때의 모양입니다."""
        runs.append(note_id)
        await asyncio.sleep(0.02)
        raise ContextUnavailableError(GONE)

    @tool("boom", response_format="content_and_artifact")
    async def boom(note_id: str) -> tuple[str, ToolResult]:
        """우리 버그를 올립니다. 문구로 덮으면 안 되는 쪽입니다."""
        runs.append(note_id)
        raise RuntimeError(BROKEN)

    return [read, down, gone, boom]


@tool("placeholder", response_format="content_and_artifact")
def _placeholder() -> tuple[str, ToolResult]:
    """카탈로그는 이름과 상한만 쓰고 이 도구를 안 부릅니다."""
    return succeeded_with("")


def _catalog() -> ToolCatalog:
    return ToolCatalog(
        tuple(
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name=f"s.{name}",
                bundle="s",
                kind="read",
                credential=None,
                build=lambda _deps: _placeholder,
            )
            for name in ("read", "down", "gone", "boom")
        )
    )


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
        message="노트 넷을 비교해 주세요",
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


async def _duplicate() -> str:
    return ALREADY


REFUSED = "그 호출은 실행하지 않았습니다"


async def _refused() -> str:
    return REFUSED


def _compiled(runs: list[str]) -> Any:
    node = build_branch(_tools(runs), _catalog(), _duplicate, _refused).graph
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    return graph.compile()


def _asked(calls: list[tuple[str, str]], offset: int) -> AIMessage:
    return AIMessage(
        "",
        tool_calls=[
            {"name": name, "args": {"note_id": note_id}, "id": f"c{offset + index}"}
            for index, (name, note_id) in enumerate(calls)
        ],
    )


async def _once(
    calls: list[tuple[str, str]], runs: list[str], context: AgentContext | None = None
) -> list[AnyMessage]:
    """한 메시지에 실린 호출 전부를 **노드 방문 한 번**으로 돌립니다."""
    result: dict[str, Any] = await _compiled(runs).ainvoke(
        {"messages": [HumanMessage("일"), _asked(calls, 0)]}, context=context or _context()
    )
    return list(result["messages"])


async def _twice(
    first: list[tuple[str, str]], second: list[tuple[str, str]], runs: list[str]
) -> list[AnyMessage]:
    """같은 턴 안에서 메시지 둘을 이어 돌립니다. 지문은 턴이 갖습니다."""
    compiled, context = _compiled(runs), _context()
    result: dict[str, Any] = await compiled.ainvoke(
        {"messages": [HumanMessage("일"), _asked(first, 0)]}, context=context
    )
    result = await compiled.ainvoke(
        {"messages": [*result["messages"], _asked(second, len(first))]}, context=context
    )
    return list(result["messages"])


def _answers(messages: list[AnyMessage]) -> list[ToolMessage]:
    return [each for each in messages if isinstance(each, ToolMessage)]


async def test_한_메시지의_직결_도구_둘이_한_왕복에_다_돈다() -> None:
    """왕복 넷이 하나가 되는 것이 이 결정의 이득 전부입니다."""
    runs: list[str] = []

    await _once([("read", "n1"), ("read", "n2")], runs)

    assert sorted(runs) == ["n1", "n2"]


async def test_한_메시지의_호출_넷에_답이_넷_남는다() -> None:
    """하나라도 답이 비면 다음 모델 호출이 400으로 죽습니다."""
    runs: list[str] = []

    messages = await _once([("read", f"n{n}") for n in range(4)], runs)

    assert [answer.tool_call_id for answer in _answers(messages)] == ["c0", "c1", "c2", "c3"]


async def test_하나가_실패해도_나머지가_돌고_모든_호출에_답하며_실패한_답은_실패로_표시된다() -> (
    None
):
    """실패한 하나가 나머지를 끊으면 병렬로 묶은 이득이 사라집니다. 실패를 성공으로 표시하면
    모델이 없는 근거를 읽은 것으로 답합니다."""
    runs: list[str] = []

    messages = await _once([("down", "n1"), ("read", "n2")], runs)
    status = {answer.tool_call_id: answer.status for answer in _answers(messages)}

    assert ("n2" in runs, status["c0"], len(status)) == (True, "error", 2)


async def test_실패한_호출은_다음_왕복에_다시_돈다() -> None:
    """실패한 것은 반복이 아니라 재시도입니다. 지문이 남으면 한 번 실패한 조회를 영영 못 합니다."""
    runs: list[str] = []

    await _twice([("down", "n1")], [("down", "n1")], runs)

    assert runs == ["n1", "n1"]


async def test_예외를_올린_호출은_그_호출에만_실패로_답하고_옆의_본문은_그대로다() -> None:
    """서버가 노트 하나에만 5xx를 내면 같이 읽은 셋의 본문까지 사라졌습니다."""
    runs: list[str] = []

    messages = await _once([("gone", "n1"), ("read", "n2")], runs)
    answers = {answer.tool_call_id: answer for answer in _answers(messages)}

    assert (
        len(answers),
        answers["c1"].content,
        (answers["c0"].status, answers["c0"].content),
    ) == (2, fence("read", "n2 본문"), ("error", notice(UNAVAILABLE)))


async def test_우리_버그도_그_호출에만_실패로_답하고_옆의_본문은_그대로다() -> None:
    """도구 하나의 결함이 턴과 형제 호출을 끊으면 사용자는 답을 통째로 잃습니다."""
    runs: list[str] = []

    messages = await _once([("boom", "n1"), ("read", "n2")], runs)
    answers = {answer.tool_call_id: answer for answer in _answers(messages)}

    assert (answers["c1"].content, answers["c0"].status) == (fence("read", "n2 본문"), "error")


async def test_우리_버그는_traceback_과_실패_수로_시끄럽게_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """문구로만 덮으면 장애가 조용해집니다. 격리하되 ERROR 와 턴 줄의 실패 수로 드러냅니다."""
    context = _context()

    with caplog.at_level(logging.ERROR):
        await _once([("boom", "n1")], [], context)

    assert (
        [(r.levelno, r.exc_info is not None) for r in caplog.records if "boom" in r.getMessage()],
        context.metrics.tool_failures,
    ) == ([(logging.ERROR, True)], 1)


async def test_격리된_실패는_다음_왕복에_다시_돈다() -> None:
    runs: list[str] = []

    await _twice([("gone", "n1")], [("gone", "n1")], runs)

    assert runs == ["n1", "n1"]


async def test_격리된_실패에_쓴_시간이_도구_시간에_남는다() -> None:
    """터진 호출이 시간에서 사라지면 도구가 총 소요의 몇 %인지가 거짓이 됩니다."""
    runs: list[str] = []
    context = _context()

    await _once([("gone", "n1")], runs, context)

    assert context.metrics.stages[TOOL] >= 0.019


async def test_한_메시지의_같은_호출_둘은_한_번만_돈다() -> None:
    """형제 호출이 둘 다 검사를 통과하면 이 이슈가 줄이려던 것이 그대로 남습니다."""
    runs: list[str] = []

    await _once([("read", "n1"), ("read", "n1")], runs)

    assert runs == ["n1"]


async def test_한_메시지에서_막힌_호출도_같은_id로_답한다() -> None:
    runs: list[str] = []

    messages = await _once([("read", "n1"), ("read", "n1")], runs)
    blocked = next(answer for answer in _answers(messages) if answer.tool_call_id == "c1")

    assert blocked.content == notice(ALREADY)


async def test_한_메시지의_첫째가_실패하면_둘째는_그_왕복에서_안_돈다() -> None:
    """앞선 호출의 실패가 같은 응답의 즉시 재시도로 이어지지 않습니다."""
    runs: list[str] = []

    await _once([("down", "n1"), ("down", "n1")], runs)

    assert runs == ["n1"]


async def test_섞인_호출에서_읽기는_돈다() -> None:
    """핸드오프가 같이 실렸다고 읽기까지 버리면 모델이 같은 읽기를 다음 왕복에 또 부릅니다."""
    runs: list[str] = []

    await _once([("handoff_linear", "n1"), ("read", "n2")], runs)

    assert runs == ["n2"]


async def test_섞인_호출의_핸드오프는_실패로_답한다() -> None:
    runs: list[str] = []

    messages = await _once([("handoff_linear", "n1"), ("read", "n2")], runs)
    handed = next(answer for answer in _answers(messages) if answer.tool_call_id == "c0")

    assert (handed.status, handed.content) == ("error", notice(REFUSED))


async def test_바인딩_안_된_호출이_여럿이어도_거절은_메시지당_한_번_센다() -> None:
    """세는 단위는 답을 못 낸 왕복입니다. 호출로 세면 되돌리는 조건의 분자가 부풀려집니다."""
    runs: list[str] = []
    context = _context()

    await _once([("handoff_linear", "n1"), ("notion_create", "n2"), ("read", "n3")], runs, context)

    assert context.metrics.refusals == 1


async def test_바인딩한_호출만_있으면_거절로_안_센다() -> None:
    runs: list[str] = []
    context = _context()

    await _once([("read", "n1"), ("read", "n2")], runs, context)

    assert context.metrics.refusals == 0
