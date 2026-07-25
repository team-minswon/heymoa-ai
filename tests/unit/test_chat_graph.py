"""채팅 그래프 — profile 선택 · 컨텍스트 조립 · 이벤트 순서.

checkpointer 없이 돕니다. checkpoint에 무엇이 남는지는 통합 테스트가 봅니다.
"""

from typing import Any

import httpx
import openai
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from heymoa_ai.domain.entities.chat import (
    ChatTurn,
    TextDelta,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.infrastructure.chat import graph as chat_graph
from heymoa_ai.infrastructure.chat.context import NoteIndex, WholeNote
from heymoa_ai.infrastructure.chat.graph import LangGraphChatAgent
from heymoa_ai.infrastructure.chat.profiles import PROFILES, select_profile
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient

NOTE_BODY: dict[str, Any] = {
    "success": True,
    "data": {
        "noteId": "0NOTE00000001",
        "title": "스프린트 회의",
        "meetingStatus": "ENDED",
        "transcript": [{"text": "배포 스크립트를 고칩시다", "startMs": 0}],
        "analysis": {"overview": "배포 논의", "actionItems": "- 고치기", "insights": ""},
    },
    "error": None,
}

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


def _client(handler: object) -> HttpContextClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")  # type: ignore[arg-type]
    return HttpContextClient(http, token="t")  # noqa: S106 — 테스트용 더미입니다


def _route(request: httpx.Request) -> httpx.Response:
    body = WORKSPACE_BODY if "/workspaces/" in request.url.path else NOTE_BODY
    return httpx.Response(200, json=body)


def _turn(
    scope: str = "note", chat_kind: str = "personal", message: str = "요약해 주세요"
) -> ChatTurn:
    return ChatTurn(
        chat_id="0CHAT00000001",
        message=message,
        scope=scope,  # type: ignore[arg-type]
        chat_kind=chat_kind,  # type: ignore[arg-type]
        workspace_id="0WS0000000001",
        note_id="0NOTE00000001" if scope == "note" else None,
        requested_by="민형",
        credentials={},
    )


def _model(*replies: str) -> GenericFakeChatModel:
    return GenericFakeChatModel(messages=iter([AIMessage(content=r) for r in replies]))


# ── profile 선택 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("chat_kind", "scope", "expected"),
    [
        ("personal", "note", "note"),
        ("personal", "workspace", "workspace"),
        # **`scope`만으로는 안 갈립니다** — 둘 다 `scope=note`로 옵니다.
        ("shared", "note", "meeting"),
        ("shared", "workspace", "workspace"),
    ],
)
def test_profile은_chatKind와_scope_조합으로_고른다(
    chat_kind: str, scope: str, expected: str
) -> None:
    assert select_profile(chat_kind, scope).key == expected  # type: ignore[arg-type]


def test_모든_profile이_레지스트리에_있다() -> None:
    assert set(PROFILES) == {"meeting", "note", "workspace"}


# ── 컨텍스트 조립 ─────────────────────────────────────────────────────────


async def test_노트_컨텍스트에_전사와_요약이_들어간다() -> None:
    text = await WholeNote().assemble(_client(_route), _turn())

    assert "배포 스크립트를 고칩시다" in text
    assert "배포 논의" in text


async def test_진행_중_회의는_요약이_없다고_적는다() -> None:
    """`analysis`가 `null`인데 아무 말도 안 하면 모델이 "요약이 없다"를 스스로 못 압니다."""
    body = {
        **NOTE_BODY,
        "data": {**NOTE_BODY["data"], "analysis": None, "meetingStatus": "IN_PROGRESS"},
    }

    text = await WholeNote().assemble(_client(lambda _: httpx.Response(200, json=body)), _turn())

    assert "진행 중" in text
    assert "배포 스크립트를 고칩시다" in text


async def test_워크스페이스_컨텍스트는_노트_목록이다() -> None:
    text = await NoteIndex().assemble(_client(_route), _turn(scope="workspace"))

    assert "스프린트 회의" in text
    assert "0NOTE00000001" in text


# ── 이벤트 순서 ───────────────────────────────────────────────────────────


async def test_토큰을_순서대로_흘리고_끝낸다() -> None:
    agent = LangGraphChatAgent(_model("안녕하세요 반갑습니다"), _client(_route))

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[0], TurnStarted)
    deltas = [e.delta for e in events if isinstance(e, TextDelta)]
    assert "".join(deltas) == "안녕하세요 반갑습니다"
    assert isinstance(events[-1], TurnFinished)
    assert events[-1].content == "안녕하세요 반갑습니다"
    assert events[-1].message_id == events[0].message_id


async def test_컨텍스트_조회_실패는_TurnFailed로_끝난다() -> None:
    """헤더가 이미 나간 뒤라 400을 못 돌려줍니다. 그래서 스트림 안에서 끝냅니다."""
    agent = LangGraphChatAgent(
        _model("안 불립니다"), _client(lambda _: httpx.Response(500, json={}))
    )

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[0], TurnStarted)
    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "CONTEXT_UNAVAILABLE"
    assert not any(isinstance(e, TurnFinished) for e in events)


async def test_LLM_장애는_다른_코드로_끝난다() -> None:
    """server가 "AI가 죽었나"와 "내가 안 줬나"를 로그에서 갈라 봅니다."""

    class Broken:
        async def ainvoke(self, *args: object, **kwargs: object) -> object:
            raise openai.APIConnectionError(request=httpx.Request("POST", "http://openai"))

    agent = LangGraphChatAgent(Broken(), _client(_route))

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "LLM_PROVIDER_ERROR"


async def test_LLM이_아닌_실패는_INTERNAL이고_예외_원문이_안_나간다() -> None:
    """checkpoint DB 장애가 `LLM_PROVIDER_ERROR`로 나가면 server가 원인을 잘못 읽습니다.

    `message`는 계약이 "UI 표시 가능한 사유"로 정의합니다 — `the connection is closed`
    같은 영문이 그대로 유저 화면에 뜨면 안 됩니다.
    """

    class Broken:
        async def ainvoke(self, *args: object, **kwargs: object) -> object:
            raise RuntimeError("the connection is closed")

    agent = LangGraphChatAgent(Broken(), _client(_route))

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "INTERNAL"
    assert "connection is closed" not in events[-1].message


# ── 프롬프트 링크 ─────────────────────────────────────────────────────────


class _Probe(BaseCallbackHandler):
    """`on_chain_start`의 metadata를 모읍니다 — langfuse가 링크를 등록하는 바로 그 자리입니다."""

    def __init__(self) -> None:
        self.metadatas: list[dict[str, Any]] = []

    def on_chain_start(
        self, serialized: Any, inputs: Any, *, metadata: Any = None, **kwargs: Any
    ) -> None:
        if metadata:
            self.metadatas.append(metadata)


async def test_langfuse_prompt가_있으면_노드가_template_metadata로_실어_보낸다(
    monkeypatch: Any,
) -> None:
    from heymoa_ai.infrastructure.prompts import ResolvedPrompt

    sentinel = object()
    monkeypatch.setattr(
        chat_graph, "resolve_prompt", lambda *a: ResolvedPrompt("시스템 지시문", sentinel)
    )
    probe = _Probe()
    agent = LangGraphChatAgent(_model("안녕하세요"), _client(_route), callbacks=[probe])

    async for _ in agent.stream(_turn()):
        pass

    linked = [m for m in probe.metadatas if m.get("langfuse_prompt") is sentinel]
    assert linked, "노드가 langfuse_prompt를 metadata로 싣지 않았습니다"


async def test_langfuse_prompt가_없으면_template를_끼우지_않는다(monkeypatch: Any) -> None:
    """비-Runnable fake·fallback 경로가 그대로 돌아야 합니다 — 링크가 없으면 direct ainvoke."""
    from heymoa_ai.infrastructure.prompts import ResolvedPrompt

    monkeypatch.setattr(
        chat_graph, "resolve_prompt", lambda *a: ResolvedPrompt("시스템 지시문", None)
    )
    probe = _Probe()
    agent = LangGraphChatAgent(_model("안녕하세요"), _client(_route), callbacks=[probe])

    async for _ in agent.stream(_turn()):
        pass

    assert not any("langfuse_prompt" in m for m in probe.metadatas)
