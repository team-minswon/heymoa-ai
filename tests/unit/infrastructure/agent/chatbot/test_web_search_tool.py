"""오케스트레이터가 웹 검색을 직접 부르고, 문이 닫히면 게이트웨이를 안 부르는가.

배포 정책과 지시문으로 그래프를 세우고 모델과 웹 검색만 대역으로 바꿉니다.
"""

import asyncio
from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.notes import MeetingStatus, NoteSnapshotDto
from heymoa.application.dto.turn_events import ToolFinished, ToolStarted, TurnEvent, TurnFinished
from heymoa.application.interfaces.web_search import WebSearch, WebSearchResult, WebSource
from heymoa.application.policies.chat import WEB_BUNDLE, ResolvedProfile
from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolCatalog
from tests.doubles.chat_models import RoleRegistry, ScriptedModel
from tests.doubles.ports import Sources
from tests.factories.chat import turn
from tests.factories.notes import DEFAULT_SUMMARY, brief, workspace
from tests.factories.policies import tool_deps

NOTE = "0N0TEA0000001"
SPEAKER = "서연"
MEMBER = "도윤"
GUEST = "하린"
POLICIES = load_policies()
SOURCE = WebSource(
    title="langgraph · PyPI", url="https://pypi.org/project/langgraph/", excerpt="1.2.12"
)


class _Web(WebSearch):
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def search(self, query: str) -> WebSearchResult:
        self.asked.append(query)
        return WebSearchResult(sources=(SOURCE,), cost=0.001)


def _api(
    *, fail: bool = False, guests: Any = None, note: Any = None, seen: list[str] | None = None
) -> AgentApi:
    """server 에이전트 읽기 대역입니다. 멤버·손님은 server 응답 모양 그대로입니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url.path)
        if fail:
            return httpx.Response(503, json={})
        if request.url.path.endswith("/members"):
            data: Any = {"members": [{"userId": "0VSER00000001", "name": MEMBER, "role": "MEMBER"}]}
        elif request.url.path == f"/internal/v1/notes/{NOTE}":
            data = note if note is not None else {"participants": [{"name": SPEAKER}]}
        elif request.url.path.endswith("/guests"):
            data = (
                guests
                if guests is not None
                else {
                    "guests": [{"guestId": "0GVEST0000001", "displayName": GUEST}],
                    "hasMore": False,
                }
            )
        else:
            raise AssertionError(f"정의하지 않은 경로입니다: {request.url.path}")
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    client = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    return AgentApi(client, "token", None)


def _call(name: str, args: dict[str, Any], call_id: str) -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def _web(
    query: str = "LangGraph 최신 버전", reason: str = "user_request", call_id: str = "w1"
) -> dict[str, Any]:
    return _call("web_search", {"query": query, "reason": reason}, call_id)


def _orchestrator(*calls: dict[str, Any]) -> ScriptedModel:
    return ScriptedModel(
        replies=[
            AIMessage("웹에서 찾아볼게요.", tool_calls=list(calls)),
            AIMessage("최신 버전은 1.2.12입니다."),
        ]
    )


def _runner(
    orchestrator: ScriptedModel,
    web: _Web,
    *,
    explorer: ScriptedModel | None = None,
    policies: Any = POLICIES,
    catalog: ToolCatalog | None = None,
    saver: InMemorySaver | None = None,
    api: AgentApi | None = None,
    sources: Sources | None = None,
) -> LangGraphAgentRunner:
    note = NoteSnapshotDto(
        NOTE,
        "출시 회의",
        MeetingStatus.ENDED,
        summary=DEFAULT_SUMMARY,
    )
    models = {"chat/base": orchestrator, "chat/scoped": orchestrator}
    if explorer is not None:
        models["explorers/meetings"] = explorer
    return LangGraphAgentRunner(
        policies.chat,
        RoleRegistry(models),
        StaticPrompts(policies.prompt_fallbacks),
        catalog or default_catalog(policies.chat.limits.rendering),
        tool_deps(web=web, web_policy=policies.chat.web_search, heymoa=api or _api()),
        TurnScopedContexts(sources or Sources(note=note, notes=workspace(brief(NOTE)))),
        saver or InMemorySaver(),
    )


async def _turn(
    runner: LangGraphAgentRunner,
    message: str = "LangGraph 최신 버전 웹에서 찾아줘",
    note_ids: tuple[str, ...] = (NOTE,),
) -> list[TurnEvent]:
    async with runner.session(
        turn(message=message, note_ids=note_ids), ToolCredentialsDto({})
    ) as session:
        return [event async for event in session.stream()]


async def test_사용자_요청이면_웹을_한_번_찾는다() -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web()), web))

    assert web.asked == ["LangGraph 최신 버전"]


async def test_웹_참여자_확인은_전사_대신_회의_상세를_읽는다() -> None:
    source = Sources(
        note=NoteSnapshotDto(NOTE, "출시 회의", MeetingStatus.ENDED, summary=DEFAULT_SUMMARY),
        notes=workspace(brief(NOTE)),
    )
    seen: list[str] = []
    web = _Web()
    await _turn(_runner(_orchestrator(_web()), web, api=_api(seen=seen), sources=source))

    assert (seen, NOTE in source.asked, web.asked) == (
        [
            f"/internal/v1/notes/{NOTE}",
            f"/internal/v1/workspaces/{turn().workspace_id}/members",
            f"/internal/v1/workspaces/{turn().workspace_id}/guests",
        ],
        False,
        ["LangGraph 최신 버전"],
    )


async def test_웹_검색_전_멤버_읽기가_끝난_뒤_손님을_읽는다() -> None:
    events: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        events.append(f"start-{name}")
        await asyncio.sleep(0)
        events.append(f"end-{name}")
        data = {
            NOTE: {"participants": []},
            "members": {"members": []},
            "guests": {"guests": [], "hasMore": False},
        }[name]
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    web = _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        api = AgentApi(client, "token", None)
        await _turn(_runner(_orchestrator(_web()), web, api=api))

    assert (events, web.asked) == (
        [
            f"start-{NOTE}",
            f"end-{NOTE}",
            "start-members",
            "end-members",
            "start-guests",
            "end-guests",
        ],
        ["LangGraph 최신 버전"],
    )


async def test_단계_카드는_검색어와_건수를_말한다() -> None:
    events = await _turn(_runner(_orchestrator(_web()), _Web()))

    started = next(event for event in events if isinstance(event, ToolStarted))
    finished = next(event for event in events if isinstance(event, ToolFinished))
    assert (started.tool, finished.summary) == (
        WEB_BUNDLE,
        "웹 검색 · 「LangGraph 최신 버전」 · 1건",
    )


async def test_탐색_보고_없이_회의에_없음이면_웹을_안_부른다() -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web(reason="not_in_meetings")), web))

    assert web.asked == []


def _report(*, exhausted: bool) -> AIMessage:
    args = {
        "findings": [],
        "headline": "",
        "searched": "N1 전사",
        "missing": ["LangGraph 다음 버전"],
        "exhausted": exhausted,
    }
    return AIMessage("", tool_calls=[_call("report_findings", args, "e1")])


@pytest.mark.parametrize(("exhausted", "asked"), [(True, 1), (False, 0)])
async def test_회의에_없음은_더_찾을_곳_없는_탐색_보고가_있어야_열린다(
    exhausted: bool, asked: int
) -> None:
    delegate = _call(
        "meetings_explore", {"question": "다음 버전", "goal": "LangGraph 다음 버전"}, "o1"
    )
    orchestrator = ScriptedModel(
        replies=[
            AIMessage("회의에서 찾아볼게요.", tool_calls=[delegate]),
            AIMessage(
                "회의에는 없어 웹에서 찾아볼게요.", tool_calls=[_web(reason="not_in_meetings")]
            ),
            AIMessage("답입니다."),
        ]
    )
    explorer = ScriptedModel(replies=[_report(exhausted=exhausted)] * 4)
    web = _Web()
    await _turn(_runner(orchestrator, web, explorer=explorer), "LangGraph 다음 버전 뭐야?")

    assert len(web.asked) == asked


async def test_턴당_상한을_넘는_호출은_웹을_안_부른다() -> None:
    web = _Web()
    await _turn(
        _runner(_orchestrator(_web(call_id="w1"), _web("LangChain 최신 버전", call_id="w2")), web)
    )

    assert len(web.asked) == POLICIES.chat.web_search.searches_per_turn


@pytest.mark.parametrize(
    "query", [f"{SPEAKER} LangGraph 발표", f"{MEMBER} LangGraph 발표", f"{GUEST} 이력", "가" * 101]
)
async def test_막힌_검색어는_웹을_안_부른다(query: str) -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web(query)), web))

    assert web.asked == []


def _delegation(enabled: bool) -> Any:
    return replace(
        POLICIES,
        chat=POLICIES.chat.model_copy(
            update={"delegation": POLICIES.chat.delegation.model_copy(update={"enabled": enabled})}
        ),
    )


@pytest.mark.parametrize("enabled", [True, False])
async def test_맡김을_켜든_끄든_오케스트레이터에_웹_검색이_있다(enabled: bool) -> None:
    orchestrator = ScriptedModel(replies=[AIMessage("답입니다")])
    await _turn(_runner(orchestrator, _Web(), policies=_delegation(enabled)))

    assert "web_search" in orchestrator.bindings[0]["tools"]


@pytest.mark.parametrize("enabled", [True, False])
def test_모든_profile_의_직결_도구에_웹_검색이_있다(enabled: bool) -> None:
    chat = _delegation(enabled).chat
    profiles = [
        chat.select_profile(turn()).model_copy(update={"spec": spec})
        for spec in chat.profiles.values()
    ]

    assert all(WEB_BUNDLE in profile.direct_tools() for profile in profiles)


async def test_웹_결과가_남은_대화를_웹_도구_없는_그래프로_이어도_답한다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """이미지를 되돌리면 지난 턴의 웹 결과는 모르는 도구 이름의 이력 글로만 남습니다."""
    saver = InMemorySaver()
    await _turn(_runner(_orchestrator(_web()), _Web(), saver=saver))
    without = ToolCatalog(
        spec
        for spec in default_catalog(POLICIES.chat.limits.rendering)._specs
        if spec.name != WEB_BUNDLE  # noqa: SLF001
    )
    monkeypatch.setattr(
        ResolvedProfile,
        "direct_tools",
        lambda self: (
            () if self.delegates() else tuple(t for s in self.explorers.values() for t in s.tools)
        ),
    )

    events = await _turn(
        _runner(
            ScriptedModel(replies=[AIMessage("이어서 답합니다.")]),
            _Web(),
            catalog=without,
            saver=saver,
        ),
        "고마워",
    )

    assert any(isinstance(event, TurnFinished) for event in events)


async def test_회의_없는_대화에서도_멤버_이름이_든_검색어는_안_보낸다() -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web(f"{MEMBER} 경력")), web), note_ids=())

    assert web.asked == []


@pytest.mark.parametrize(
    ("resource", "status"), [(NOTE, 503), (NOTE, 403), ("members", 503), ("guests", 503)]
)
async def test_참여자_확인에_실패하면_후속조회와_웹_검색을_안_보낸다(
    resource: str, status: int
) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        seen.append(name)
        if name == resource:
            return httpx.Response(status, json={})
        data: dict[str, Any] = {"participants": []} if name == NOTE else {"members": []}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    web = _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        events = await _turn(
            _runner(_orchestrator(_web()), web, api=AgentApi(client, "token", None))
        )

    results = [event.status for event in events if isinstance(event, ToolFinished)]
    sequence = [NOTE, "members", "guests"]
    assert (seen, web.asked, results) == (sequence[: sequence.index(resource) + 1], [], ["error"])


@pytest.mark.parametrize(
    "note",
    [
        {},
        {"participants": None},
        {"participants": [], "hasMore": True},
        {"participants": [{}]},
        {"participants": [None]},
        {"participants": [{"name": 42}]},
    ],
)
async def test_회의_참여자_응답이_없거나_잘리면_웹에_검색어를_안_보낸다(note: Any) -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web()), web, api=_api(note=note)))

    assert web.asked == []


@pytest.mark.parametrize(
    "guests",
    [
        {},
        {"guests": None},
        {"guests": [], "hasMore": True},
        {"guests": [{}]},
        {"guests": [None]},
        {"guests": [{"displayName": 42}]},
    ],
    ids=["키없음", "목록아님", "잘림", "이름키없음", "항목아님", "이름아님"],
)
async def test_손님_응답_모양이_다르거나_잘리면_검색어를_안_보낸다(guests: Any) -> None:
    web = _Web()
    await _turn(_runner(_orchestrator(_web()), web, api=_api(guests=guests)))

    assert web.asked == []


class _Tricky(_Web):
    async def search(self, query: str) -> WebSearchResult:
        title = "진짜](https://evil.example) [가짜"
        source = WebSource(title=title, url="https://a.example/", excerpt="(발췌) [x](y)")
        return WebSearchResult(sources=(source,), cost=0.0)


async def test_출처_글의_괄호는_링크를_끊지_못한다() -> None:
    orchestrator = _orchestrator(_web())
    await _turn(_runner(orchestrator, _Tricky()))

    result = next(
        str(each.content) for each in orchestrator.prompts[-1] if isinstance(each, ToolMessage)
    )
    assert result.count("](") == 1
    assert "](https://a.example/)" in result
