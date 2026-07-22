"""도구 레지스트리와 바인딩 필터.

**이 파일에서 가장 값이 나가는 건 "모델이 워크스페이스를 못 정한다"입니다.**
도구 인자가 되는 순간 모델이 남의 워크스페이스를 찍을 수 있습니다.
"""

from typing import Any

import httpx
import pytest
from langchain_openai import ChatOpenAI

from heymoa_ai.infrastructure.chat.profiles import PROFILES
from heymoa_ai.infrastructure.chat.tools.registry import TOOLS, ToolSpec, tools_for
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore

WORKSPACE_BODY: dict[str, Any] = {
    "success": True,
    "data": {
        "notes": [
            {
                "noteId": "0NOTE00000001",
                "title": "스프린트 회의",
                "meetingStatus": "ENDED",
                "createdAt": "2026-07-22T00:00:00Z",
                "hasAnalysis": True,
            }
        ]
    },
    "error": None,
}


class _FakeEmbeddings:
    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


def _route(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=WORKSPACE_BODY)


def _deps(handler: Any = _route) -> ChatDeps:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return ChatDeps(
        context_client=HttpContextClient(http, token="t"),  # noqa: S106 — 테스트용 더미입니다
        embeddings=_FakeEmbeddings(),
        # 이 파일은 DB를 안 칩니다 — 바인딩 스키마만 봅니다.
        store=PgEmbeddingStore(None),  # type: ignore[arg-type]
    )


def _model_sees() -> dict[str, Any]:
    """**모델에게 실제로 나가는 JSON**을 돌려줍니다. 우리 타입이 아니라 provider가 보는 것입니다."""
    bound = ChatOpenAI(model="gpt-5", api_key="x").bind_tools(  # type: ignore[arg-type]
        tools_for(_deps(), {})
    )
    tools: list[dict[str, Any]] = bound.kwargs["tools"]  # type: ignore[attr-defined]
    return {t["function"]["name"]: t["function"]["parameters"] for t in tools}


# ── 모델이 워크스페이스를 못 정합니다 ─────────────────────────────────


@pytest.mark.parametrize("name", ["notes.list", "transcripts.search"])
def test_모델은_workspace_id를_못_정한다(name: str) -> None:
    """**도구 인자가 되는 순간 모델이 남의 워크스페이스를 찍을 수 있습니다.**

    `runtime: ToolRuntime[ChatContext]` 인자는 `tool_call_schema`에서 빠집니다.
    여기서 보는 건 실제로 provider에게 나가는 JSON입니다 — 우리 타입이 아니라.
    """
    schemas = _model_sees()

    fields = set(schemas[name].get("properties", {}))
    assert "workspace_id" not in fields
    assert "workspaceId" not in fields
    assert "runtime" not in fields, "runtime이 새면 모델이 컨텍스트를 통째로 조작합니다"


def test_notes_read만_note_id를_인자로_받는다() -> None:
    """목록·검색 결과에서 골라야 해서 이건 모델이 정합니다. 경계는 server가 겁니다."""
    schemas = _model_sees()

    assert set(schemas["notes.read"]["properties"]) == {"note_id"}
    assert "note_id" not in schemas["notes.list"].get("properties", {})


# ── 바인딩 필터 ───────────────────────────────────────────────────────


def test_내부_도구_셋이_전부_보인다() -> None:
    assert {t.name for t in tools_for(_deps(), {})} == {
        "notes.list",
        "notes.read",
        "transcripts.search",
    }


def test_연동_안_된_provider의_도구는_안_보인다() -> None:
    """없는 도구를 부르고 실패하는 것보다 아예 안 보이는 게 낫습니다."""
    linear = ToolSpec(
        name="linear.search",
        kind="read",
        credential="linear",
        build=lambda d: object(),  # type: ignore[arg-type,return-value]
    )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("heymoa_ai.infrastructure.chat.tools.registry.TOOLS", (*TOOLS, linear))
        without = {t.name for t in tools_for(_deps(), {})}

    assert "linear.search" not in without


def test_연동된_provider의_도구는_보인다() -> None:
    """**반환 목록을 봐야 합니다.** `build`가 불렸는지만 보면, 전부 만든 뒤 버리는 구현에서도
    초록입니다 — 그러면 연동된 도구가 영영 안 보이는데 아무도 모릅니다."""

    class _Fake:
        name = "linear.search"

    linear = ToolSpec(
        name="linear.search",
        kind="read",
        credential="linear",
        build=lambda deps: _Fake(),  # type: ignore[arg-type,return-value]
    )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("heymoa_ai.infrastructure.chat.tools.registry.TOOLS", (*TOOLS, linear))
        names = {t.name for t in tools_for(_deps(), {"linear": "token"})}

    assert "linear.search" in names


def test_note_profile은_도구를_안_쓴다() -> None:
    """그 노트를 이미 통째로 갖고 있어서 검색이 컨텍스트를 중복시킵니다. 기획의 "즉답"입니다."""
    assert PROFILES["note"].tools is False
    assert PROFILES["workspace"].tools is True


def test_모든_도구가_read다() -> None:
    """`kind`는 이 이슈에서 안 쓰이지만 APP-79의 승인 게이트가 이 값에 걸립니다."""
    assert {spec.kind for spec in TOOLS} == {"read"}
