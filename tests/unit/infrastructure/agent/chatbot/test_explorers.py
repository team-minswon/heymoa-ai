"""오케스트레이터가 탐색 agent 에 맡기고, 탐색 agent 가 도구로 찾아 발견을 보고하고, 답이 그 번호를 잇는가.

배포 정책(`profiles.yml`)과 배포 지시문으로 그래프를 세우고 모델만 대본으로 바꿉니다. 조립·라우팅·스트림·
checkpoint 가 실제와 같은 길을 지납니다.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.notes import MeetingStatus, NoteSnapshot, SpokenLine
from heymoa.application.dto.turn_events import (
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    TurnEvent,
    TurnFinished,
)
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools import default_catalog
from tests.doubles.chat_models import RoleRegistry, ScriptedModel
from tests.doubles.ports import Sources
from tests.factories.chat import turn
from tests.factories.notes import DEFAULT_SUMMARY, brief, workspace
from tests.factories.policies import tool_deps

NOTE = "0NOTEA0000001"
SAID = "제출은 11월 17일로 다시 잡겠습니다."
INNER = "내부에서만 쓰는 정리 문장입니다"
QUESTION = "제출일이 지금 언제예요?"
POLICIES = load_policies()


class _Search:
    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        hit = SearchHit(NOTE, SAID, 60_000)
        return [RetrievedHit(hit, frozenset({RetrievalChannel.VECTOR}))]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(note_ids)


def _call(name: str, args: dict[str, Any], call_id: str) -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def _delegate(call_id: str = "o1") -> dict[str, Any]:
    return _call(
        "meetings_explore", {"question": QUESTION, "goal": "앱 스토어 제출일의 지금 값"}, call_id
    )


def _report(missing: list[str] | None = None, call_id: str = "e2") -> AIMessage:
    finding = {
        "target": "transcript",
        "certainty": "confirmed",
        "fact": "앱 스토어 제출은 11월 17일입니다",
        "refs": ["N1"],
        "meeting": "N1 출시 회의",
        "when": "1:00",
        "previous": "",
    }
    args = {
        "findings": [finding],
        "searched": "N1 전사",
        "missing": missing or [],
        "exhausted": False,
    }
    return AIMessage(INNER, tool_calls=[_call("report_findings", args, call_id)])


def _explorer(*replies: AIMessage) -> ScriptedModel:
    search = _call("transcripts_search", {"queries": ["제출일"], "notes": ["N1"]}, "e1")
    return ScriptedModel(
        replies=[AIMessage("전사에서 제출일을 찾습니다.", tool_calls=[search]), *replies]
    )


def _orchestrator(*first_calls: dict[str, Any]) -> ScriptedModel:
    return ScriptedModel(
        replies=[
            AIMessage("제출일을 찾아볼게요.", tool_calls=list(first_calls or (_delegate(),))),
            AIMessage("제출일은 11월 17일입니다[N1]."),
        ]
    )


def _runner(models: dict[str, ScriptedModel], policies: Any = POLICIES) -> LangGraphAgentRunner:
    note = NoteSnapshot(
        NOTE, "출시 회의", MeetingStatus.ENDED, (SpokenLine(SAID, 60_000, "서연"),), DEFAULT_SUMMARY
    )
    sources = Sources(note=note, notes=workspace(brief(NOTE)))
    return LangGraphAgentRunner(
        policies.chat,
        RoleRegistry(models),
        StaticPrompts(policies.prompt_fallbacks),
        default_catalog(policies.chat.limits.rendering),
        tool_deps(search=_Search()),
        TurnScopedContexts(sources),
        InMemorySaver(),
    )


async def _turn(runner: LangGraphAgentRunner, project_ids: tuple[str, ...] = ()) -> list[TurnEvent]:
    chat_turn = turn(message=QUESTION, note_ids=(NOTE,), project_ids=project_ids)
    async with runner.session(chat_turn, ToolCredentials({})) as session:
        return [event async for event in session.stream()]


def _started(events: list[TurnEvent]) -> list[str]:
    return [event.tool for event in events if isinstance(event, ToolStarted)]


async def test_위임과_탐색_안의_도구가_단계_줄로_선다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    assert _started(events) == ["meetings.explore", "transcripts.search"]


async def test_위임_앞_한_문장이_답의_첫_토큰으로_나간다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    first = next(event for event in events if isinstance(event, TextDelta))
    assert first.delta.startswith("제출")


async def test_탐색_agent_의_계획_문장은_생각_줄로_선다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    assert "전사에서 제출일을 찾습니다." in "".join(
        event.text for event in events if isinstance(event, ThinkingDelta)
    )


async def test_탐색_agent_의_내부_글은_화면에_안_나간다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    shown = [getattr(event, "delta", "") + getattr(event, "text", "") for event in events]
    assert all(INNER not in each for each in shown)


async def test_위임_카드는_발견_수를_말한다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    finished = [event.summary for event in events if isinstance(event, ToolFinished)]
    assert "회의 탐색 · 앱 스토어 제출일의 지금 값 · 1건" in finished


async def test_오케스트레이터는_발견을_번호와_함께_받는다() -> None:
    orchestrator = _orchestrator()
    await _turn(_runner({"chat/note": orchestrator, "explorers/meetings": _explorer(_report())}))

    found = next(m for m in orchestrator.prompts[1] if isinstance(m, ToolMessage))
    assert "앱 스토어 제출은 11월 17일입니다[N1]" in str(found.content)


async def test_오케스트레이터는_탐색_안의_원_도구_결과를_안_받는다() -> None:
    """분리의 값이 여기 있습니다. 원 결과는 탐색 agent 안에서만 삽니다."""
    orchestrator = _orchestrator()
    await _turn(_runner({"chat/note": orchestrator, "explorers/meetings": _explorer(_report())}))

    assert all(SAID not in str(m.content) for m in orchestrator.prompts[1])


async def test_답의_표식이_발견의_번호로_이어진다() -> None:
    events = await _turn(
        _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    )

    finished = next(event for event in events if isinstance(event, TurnFinished))
    assert finished.content == "제출일을 찾아볼게요.\n제출일은 11월 17일입니다."


async def test_checkpoint_에_탐색_안의_원_결과가_남지_않는다() -> None:
    runner = _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    await _turn(runner)

    saved = await runner._graph_for(  # noqa: SLF001 — checkpoint 를 직접 봐야 하는 자리입니다
        POLICIES.chat.select_profile(turn(note_ids=(NOTE,)))
    ).aget_state({"configurable": {"thread_id": turn().chat_id}})
    assert SAID not in str(saved.values)


async def test_못_찾은_하위_질문이_남으면_한_번_더_찾게_돌려보낸다() -> None:
    explorer = _explorer(_report(missing=["처음 정한 날짜"], call_id="e2"), _report(call_id="e3"))
    await _turn(_runner({"chat/note": _orchestrator(), "explorers/meetings": explorer}))

    assert explorer.calls == 3


async def test_마지막_걸음에는_보고만_하게_한다() -> None:
    """상한에 닿아도 찾은 것이 버려지지 않게 마지막 호출은 보고 도구 하나만 바인딩합니다."""
    search = _call("transcripts_search", {"queries": ["제출일"]}, "e1")
    looping = ScriptedModel(replies=[AIMessage("", tool_calls=[search])])
    await _turn(_runner({"chat/note": _orchestrator(), "explorers/meetings": looping}))

    assert looping.bindings[-1] == {"tools": ["report_findings"], "tool_choice": "report_findings"}


async def test_두_탐색을_한_응답에_맡기면_함께_돌고_오케스트레이터는_한_번_더_돈다() -> None:
    knowledge = _call("knowledge_explore", {"question": QUESTION, "goal": "승인된 제출일"}, "o2")
    orchestrator = _orchestrator(_delegate("o1"), knowledge)
    knowledge_report = AIMessage(
        "",
        tool_calls=[
            _call(
                "report_findings",
                {"findings": [], "searched": "K", "missing": ["승인된 제출일"], "exhausted": True},
                "k1",
            )
        ],
    )
    runner = _runner(
        {
            "chat/note": orchestrator,
            "explorers/meetings": _explorer(_report()),
            "explorers/knowledge": ScriptedModel(replies=[knowledge_report]),
        }
    )

    await _turn(runner, project_ids=("0PROJECT00001",))

    answered = [m.tool_call_id for m in orchestrator.prompts[1] if isinstance(m, ToolMessage)]
    assert (sorted(answered), orchestrator.calls) == (["o1", "o2"], 2)


async def test_선택_프로젝트가_없으면_지식_탐색을_안_보인다() -> None:
    orchestrator = _orchestrator()
    await _turn(_runner({"chat/note": orchestrator, "explorers/meetings": _explorer(_report())}))

    assert "knowledge_explore" not in orchestrator.bindings[0]["tools"]


async def test_맡기는_구조를_끄면_읽기_도구가_오케스트레이터에_직결된다() -> None:
    off = replace(
        POLICIES,
        chat=POLICIES.chat.model_copy(
            update={"delegation": POLICIES.chat.delegation.model_copy(update={"enabled": False})}
        ),
    )
    direct = ScriptedModel(replies=[AIMessage("답입니다")])
    await _turn(_runner({"chat/scoped": direct}, off))

    assert (
        "transcripts_search" in direct.bindings[0]["tools"],
        "meetings_explore" in direct.bindings[0]["tools"],
    ) == (True, False)


async def test_맡긴_수와_탐색_호출을_센다() -> None:
    runner = _runner({"chat/note": _orchestrator(), "explorers/meetings": _explorer(_report())})
    chat_turn = turn(message=QUESTION, note_ids=(NOTE,))
    async with runner.session(chat_turn, ToolCredentials({})) as session:
        [event async for event in session.stream()]
        metrics = session._context.metrics  # type: ignore[attr-defined]  # noqa: SLF001

    assert (metrics.delegations, metrics.explorer_calls) == (1, 2)
