"""외부 도구를 진짜 네트워크 없이 한 번 돌리는 자리.

Linear도 GitHub도 같은 것을 요구합니다 — `ToolDeps` 하나, 턴 맥락 하나, 그리고 나간
요청을 볼 자리. provider마다 다른 것은 자격 키 이름뿐이라 그것만 인자로 받습니다.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.domain.entities.chat import ChatScope, ChatTurn
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["Handler", "echoing", "failing", "replies", "run", "token_for"]

type Handler = Callable[[httpx.Request], httpx.Response]


def token_for(provider: str) -> str:
    """그 provider의 자격 자리표시자입니다. 값 자체는 아무 의미가 없습니다."""
    return f"{provider}-token"


def _runtime(providers: tuple[str, ...]) -> ToolRuntime[AgentContext]:
    """`ToolNode`가 주입하는 것을 손으로 만듭니다. 도구가 읽는 것은 맥락뿐입니다."""
    context = AgentContext(
        turn=ChatTurn(
            chat_id="0CHAT00000001",
            message="이슈로 만들어 주세요",
            scope=ChatScope.WORKSPACE,
            workspace_id="0WS0000000001",
        ),
        credentials=ToolCredentials({name: token_for(name) for name in providers}),
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key="t"),
    )
    return ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


def replies(body: Any, sent: list[dict[str, Any]] | None = None, status: int = 200) -> Handler:
    """`body`를 그대로 돌려주고, `sent`를 주면 보낸 본문을 거기 쌓습니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        if sent is not None:
            sent.append(json.loads(request.content) if request.content else {})
        return httpx.Response(status, json=body)

    return handler


def echoing(sent: list[httpx.Request]) -> Handler:
    """요청 자체를 쌓습니다. 헤더나 URL을 봐야 할 때 씁니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    return handler


def failing(exc: Exception) -> Handler:
    """전송 자체가 실패하는 상황입니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


async def run(
    build: Callable[[ToolDeps], BaseTool],
    handler: Handler,
    *,
    providers: tuple[str, ...] = ("linear", "github"),
    **kwargs: Any,
) -> ToolResult:
    """도구를 한 번 돌리고 artifact를 돌려줍니다.

    artifact가 없으면 실패로 봅니다 — 도구는 성패를 문자열이 아니라 타입으로 알립니다.
    """
    deps = ToolDeps(search=None, external=Transport(httpx.MockTransport(handler)))  # type: ignore[arg-type]
    message = await build(deps).ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "t",
            "args": {**kwargs, "runtime": _runtime(providers)},
        }
    )
    artifact = ToolResult.of(message.artifact)
    assert artifact is not None, "도구가 artifact를 안 실었습니다"
    return artifact
