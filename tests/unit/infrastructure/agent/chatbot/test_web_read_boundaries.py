"""웹 검색 보조 HTTP가 턴의 읽기 자리와 취소·다른 턴의 경계를 지키는지 확인합니다."""

import asyncio
from dataclasses import replace
from typing import Any, Literal

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.application.dto.turn_events import ToolFinished, TurnFinished
from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.web import build_web_search
from tests.factories.chat import context
from tests.factories.policies import tool_deps
from tests.unit.infrastructure.agent.chatbot.test_web_search_tool import (
    NOTE,
    POLICIES,
    _orchestrator,
    _runner,
    _turn,
    _Web,
    _web,
)


def _response(request: httpx.Request) -> httpx.Response:
    data: dict[str, Any]
    if request.url.path == f"/internal/v1/notes/{NOTE}":
        data = {"participants": []}
    elif request.url.path.endswith("/members"):
        data = {"members": []}
    else:
        data = {"guests": [], "hasMore": False}
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


class _ReadWindow(asyncio.Semaphore):
    def __init__(self) -> None:
        super().__init__(1)
        self.waiting = asyncio.Event()

    async def acquire(self) -> Literal[True]:
        if self.locked():
            self.waiting.set()
        return await super().acquire()


async def _execute(api: AgentApi, web: _Web, ctx: AgentContext) -> ToolMessage:
    tool = build_web_search(
        tool_deps(web=web, web_policy=POLICIES.chat.web_search, heymoa=api),
        POLICIES.chat.limits.rendering,
    )
    graph = StateGraph(ProviderState, context_schema=AgentContext)
    graph.add_node("web", ToolNode([tool], messages_key=PROVIDER_MESSAGES))
    graph.add_edge(START, "web")
    out = await graph.compile().ainvoke(
        {PROVIDER_MESSAGES: [AIMessage("", tool_calls=[_web()])]},
        context=ctx,
    )
    message = out[PROVIDER_MESSAGES][-1]
    assert isinstance(message, ToolMessage)
    return message


async def test_다른_읽기가_턴의_자리를_쓰는_동안_웹_보조_HTTP는_시작하지_않는다() -> None:
    window = _ReadWindow()
    ctx = replace(context(message="웹에서 버전을 찾아줘"), reads=window)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path.rsplit("/", 1)[-1])
        return _response(request)

    web = _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        await window.acquire()
        task = asyncio.create_task(_execute(AgentApi(client, "token", None), web, ctx))
        try:
            await asyncio.wait_for(window.waiting.wait(), 1)
            before_release = list(seen)
        finally:
            window.release()
            result = await task
    assert (before_release, seen, result.status, web.asked) == (
        [],
        ["members", "guests"],
        "success",
        ["LangGraph 최신 버전"],
    )


async def test_멤버_HTTP가_취소되면_손님과_외부_웹을_시작하지_않는다() -> None:
    seen: list[str] = []
    entered = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        seen.append(name)
        if name == "members":
            entered.set()
            await asyncio.Event().wait()
        return _response(request)

    web = _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        task = asyncio.create_task(
            _turn(_runner(_orchestrator(_web()), web, api=AgentApi(client, "token", None)))
        )
        try:
            await asyncio.wait_for(entered.wait(), 5)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert (seen, web.asked) == ([NOTE, "members"], [])


async def test_멤버_이름_응답이_잘못되면_손님과_외부_웹을_시작하지_않는다() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        seen.append(name)
        if name == "members":
            return httpx.Response(
                200, json={"success": True, "data": {"members": [{}]}, "error": None}
            )
        return _response(request)

    web = _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        events = await _turn(
            _runner(_orchestrator(_web()), web, api=AgentApi(client, "token", None))
        )

    assert (
        seen,
        web.asked,
        [event.status for event in events if isinstance(event, ToolFinished)],
    ) == ([NOTE, "members"], [], ["error"])


async def test_한_턴의_멤버_HTTP가_대기해도_다른_턴의_웹_검색은_끝난다() -> None:
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/members") and not entered.is_set():
            entered.set()
            await release.wait()
        return _response(request)

    first_web, second_web = _Web(), _Web()
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        api = AgentApi(client, "token", None)
        first = asyncio.create_task(_turn(_runner(_orchestrator(_web()), first_web, api=api)))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            second = await asyncio.wait_for(
                _turn(_runner(_orchestrator(_web()), second_web, api=api)), 5
            )
            still_waiting = not first.done()
        finally:
            release.set()
            await first
    assert (still_waiting, second_web.asked, isinstance(second[-1], TurnFinished)) == (
        True,
        ["LangGraph 최신 버전"],
        True,
    )
