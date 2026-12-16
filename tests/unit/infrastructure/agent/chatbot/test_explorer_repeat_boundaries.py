"""반복 판정은 같은 탐색의 앞선 동일 조회에만 적용합니다."""

from collections.abc import Sequence
from dataclasses import replace

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.notes import NoteSnapshotDto, SpokenLineDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.tools import default_catalog
from tests.doubles.chat_models import RoleRegistry, ScriptedModel
from tests.doubles.ports import Sources
from tests.factories.notes import brief, snapshot, workspace
from tests.factories.policies import tool_deps
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    NOTE,
    POLICIES,
    QUESTION,
    SAID,
    _call,
    _CountingSearch,
    _orchestrator,
    _report,
    _runner,
    _search,
    _turn,
)

OTHER = "0NOTEB0000002"
TEXTS = {NOTE: "첫 회의의 제출일은 금요일입니다", OTHER: "둘째 회의의 제출일은 월요일입니다"}


class _Notes(Sources):
    async def note(self, note_id: str) -> NoteSnapshotDto:
        return replace(snapshot(note_id), lines=(SpokenLineDto(TEXTS[note_id], 0),))


class _ScopedSearch:
    def __init__(self) -> None:
        self.scopes: list[tuple[str, ...]] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.scopes.append(scope.note_ids)
        return [
            RetrievedHitDto(SearchHitVo(each, TEXTS[each], 0), frozenset({RetrievalChannel.VECTOR}))
            for each in scope.note_ids
        ][:limit]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(note_ids)


async def test_맡은_회의가_없으면_같은_질의라도_서로_다른_유효_회의는_읽는다() -> None:
    search = _ScopedSearch()
    calls = [
        _call("transcripts_search", {"queries": ["제출일"], "notes": [label]}, f"e{i}")
        for i, label in enumerate(("N1", "N2"))
    ]
    explorer = ScriptedModel(replies=[AIMessage("", tool_calls=calls), _report(exhausted=True)])
    runner = LangGraphAgentRunner(
        POLICIES.chat,
        RoleRegistry({"chat/base": _orchestrator(), "explorers/meetings": explorer}),
        StaticPrompts(POLICIES.prompt_fallbacks),
        default_catalog(POLICIES.chat.limits.rendering),
        tool_deps(search=search),
        TurnScopedContexts(_Notes(notes=workspace(brief(NOTE), brief(OTHER)))),
        InMemorySaver(),
    )

    await _turn(runner, note_ids=(NOTE, OTHER))

    answers = [m for m in explorer.prompts[-1] if isinstance(m, ToolMessage)]
    assert (
        search.scopes,
        [
            (m.tool_call_id, TEXTS[note_id] in str(m.content))
            for m, note_id in zip(answers, (NOTE, OTHER), strict=True)
        ],
    ) == ([(NOTE,), (OTHER,)], [("e0", True), ("e1", True)])


async def test_이전_응답과_call_id가_같아도_앞선_동일_조회를_보며_두_답을_남긴다() -> None:
    search = _CountingSearch()
    repeated = AIMessage("", tool_calls=[_search("제출일", "same-id")])
    explorer = ScriptedModel(replies=[repeated, repeated, _report(exhausted=True)])

    await _turn(
        _runner({"chat/base": _orchestrator(), "explorers/meetings": explorer}, search=search)
    )

    answers = [m for m in explorer.prompts[-1] if isinstance(m, ToolMessage)]
    assert (
        search.asked,
        [m.tool_call_id for m in answers],
        [SAID in str(m.content) for m in answers],
    ) == (["제출일"], ["same-id", "same-id"], [True, False])


async def test_같은_응답의_ABA는_AB만_읽고_세_답과_첫_근거를_유지한다() -> None:
    search = _CountingSearch()
    calls = [_search(query, f"e{i}") for i, query in enumerate(("제출일", "변경 이유", "제출일"))]
    explorer = ScriptedModel(replies=[AIMessage("", tool_calls=calls), _report(exhausted=True)])

    await _turn(
        _runner({"chat/base": _orchestrator(), "explorers/meetings": explorer}, search=search)
    )

    answers = [m for m in explorer.prompts[-1] if isinstance(m, ToolMessage)]
    assert (
        search.asked,
        [m.tool_call_id for m in answers],
        [SAID in str(m.content) for m in answers],
    ) == (["제출일", "변경 이유"], ["e0", "e1", "e2"], [True, True, False])


async def test_다른_위임에서는_같은_조회도_앞선_탐색과_독립적으로_실행한다() -> None:
    search = _CountingSearch()
    handoffs = [
        _call("meetings_explore", {"question": QUESTION, "goal": goal, "notes": ["N1"]}, f"o{i}")
        for i, goal in enumerate(("제출일 확인", "제출일과 일정 대조"))
    ]
    orchestrator = ScriptedModel(
        replies=[
            *(AIMessage("", tool_calls=[call]) for call in handoffs),
            AIMessage("확인했습니다"),
        ]
    )
    explorer = ScriptedModel(
        replies=[
            AIMessage("", tool_calls=[_search("제출일", "e1")]),
            _report(exhausted=True),
            AIMessage("", tool_calls=[_search("제출일", "e1")]),
            _report(exhausted=True),
        ]
    )

    await _turn(_runner({"chat/base": orchestrator, "explorers/meetings": explorer}, search=search))

    assert (
        search.asked,
        [
            [SAID in str(m.content) for m in explorer.prompts[at] if isinstance(m, ToolMessage)]
            for at in (1, 3)
        ],
        [m.tool_call_id for m in orchestrator.prompts[-1] if isinstance(m, ToolMessage)],
    ) == (["제출일", "제출일"], [[True], [True]], ["o0", "o1"])
