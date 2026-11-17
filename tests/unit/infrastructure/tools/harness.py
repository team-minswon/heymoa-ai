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

from heymoa.application.interfaces.write_intents import WriteIntents
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context, token_for
from tests.factories.policies import tool_deps, transport

__all__ = ["Handler", "failing", "replies", "run", "token_for"]

type Handler = Callable[[httpx.Request], httpx.Response]


def _runtime(
    providers: tuple[str, ...],
    tool_call_id: str,
    chat_id: str | None,
    state: dict[str, Any] | None = None,
) -> ToolRuntime[AgentContext]:
    """`ToolNode`가 주입하는 것을 손으로 만듭니다. 도구가 읽는 것은 맥락뿐입니다."""
    return ToolRuntime(
        state=state or {},
        context=context(*providers, **({} if chat_id is None else {"chat_id": chat_id})),
        config={},
        stream_writer=lambda _: None,
        tool_call_id=tool_call_id,
        store=None,
    )


def replies(body: Any, sent: list[dict[str, Any]] | None = None, status: int = 200) -> Handler:
    """`body`를 그대로 돌려주고, `sent`를 주면 보낸 본문을 거기 쌓습니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        if sent is not None:
            sent.append(json.loads(request.content) if request.content else {})
        return httpx.Response(status, json=body)

    return handler


def failing(exc: Exception) -> Handler:
    """전송 자체가 실패하는 상황입니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


PROVIDERS = ("linear", "github")
"""연동된 것으로 치는 provider들입니다. 도구가 자격을 못 찾으면 401로 끝나서 검사가 흐려집니다."""


async def run(
    build: Callable[[ToolDeps], BaseTool],
    handler: Handler,
    *,
    external_writes: bool = True,
    tool_call_id: str = "c1",
    chat_id: str | None = None,
    state: dict[str, Any] | None = None,
    intents: WriteIntents | None = None,
    **kwargs: Any,
) -> ToolResult:
    """도구를 한 번 돌리고 artifact를 돌려줍니다.

    artifact가 없으면 실패로 봅니다 — 도구는 성패를 문자열이 아니라 타입으로 알립니다.
    쓰기는 기본으로 열어 둡니다. 요청 조립을 보려는 자리라서입니다.
    """
    deps = tool_deps(
        external=transport(httpx.MockTransport(handler)),
        external_writes=external_writes,
        intents=intents,
    )
    message = await build(deps).ainvoke(
        {
            "type": "tool_call",
            "id": tool_call_id,
            "name": "t",
            "args": {**kwargs, "runtime": _runtime(PROVIDERS, tool_call_id, chat_id, state)},
        }
    )
    artifact = ToolResult.from_artifact(message.artifact)
    assert artifact is not None, "도구가 artifact를 안 실었습니다"
    return artifact
