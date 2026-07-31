"""채팅 SSE — 실제 앱 + 실제 Postgres checkpointer.

이 파일이 이 이슈의 진짜 검증점입니다. 셋을 봅니다.

1. **checkpoint 행에 전사도 크리덴셜도 없다** — 단위 테스트로는 못 봅니다. 실제로 DB에 씁니다
2. **2턴이 이어진다** — checkpointer가 붙어 있어야만 참입니다
3. **매 턴 컨텍스트를 다시 당긴다** — 진행 중 회의 스냅숏 갱신의 근거입니다

LLM은 가짜, heymoa-server는 `MockTransport`입니다. 진짜인 것은 앱과 DB입니다.

**여기서 타이밍을 재려 하지 마세요.** `ASGITransport`는 앱을 끝까지 돌려 응답 본문을
전부 모은 뒤에야 돌려줍니다 — 프레임이 언제 나갔든 클라이언트에는 마지막에 한꺼번에
도착합니다. 스트리밍이 실제로 흐르는지는 진짜 소켓이 필요하고,
`test_chat_stream_timing.py`가 uvicorn을 띄워서 봅니다 (APP-203).
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, text

from heymoa_ai.platform.bootstrap.app import create_app
from tests.integration.conftest import app_settings, compose_fake

CHAT_ID = "0K9GVJT2C4Q2A"
NOTE_ID = "0NOTE00000001"
WORKSPACE_ID = "0WS0000000001"
TRANSCRIPT = "배포 스크립트를 반드시 고쳐야 합니다"
CREDENTIAL = "linear-secret-token-do-not-persist"

NOTE_BODY: dict[str, Any] = {
    "success": True,
    "data": {
        "noteId": NOTE_ID,
        "title": "스프린트 회의",
        "meetingStatus": "IN_PROGRESS",
        "transcript": [{"text": TRANSCRIPT, "startMs": 0}],
        "analysis": None,
    },
    "error": None,
}


class _Server:
    """heymoa-server 내부 조회 API 대역. 호출 횟수를 셉니다."""

    def __init__(self, status: int = 200) -> None:
        self.calls: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        return httpx.Response(200, json=NOTE_BODY)


def _checkpoint_dump(url: str) -> bytes:
    """checkpoint 세 테이블의 모든 셀을 바이트로 이어 붙입니다.

    **문자열로 비교하면 안 됩니다.** state는 msgpack `bytea`로 저장돼서 `str(row)`을 하면
    한글이 `\\xed\\x95\\x9c` 이스케이프로 보입니다 — "전사가 없다"가 항상 참이 되어
    이 검사가 조용히 무의미해집니다. UTF-8 바이트로 찾습니다.
    """
    chunks: list[bytes] = []
    engine = create_engine(url)
    with engine.begin() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            for row in conn.execute(text(f"SELECT * FROM {table}")):  # noqa: S608 — 상수입니다
                for cell in row:
                    chunks.append(
                        bytes(cell) if isinstance(cell, memoryview | bytes) else str(cell).encode()
                    )
    engine.dispose()
    return b"".join(chunks)


class _SpyModel(GenericFakeChatModel):
    """모델에 실제로 넘어간 메시지를 받아 적습니다.

    이게 없으면 "2턴이 이어진다"를 못 봅니다 — 가짜 모델은 히스토리와 무관하게 iterator
    순서로 뱉고, checkpoint 행은 `thread_id`가 턴마다 달라도(= 대화가 안 이어져도) 둘 다
    남습니다. 즉 배선이 깨져도 초록이 됩니다.
    """

    prompts: list[list[Any]] = []
    bound: list[str] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_SpyModel":
        """**무엇이 바인딩됐는지만 적어둡니다.** 부모는 여기서 `NotImplementedError`를 냅니다.

        `note` profile에 외부 연동 도구가 붙으면서(APP-291) 이 경로를 실제로 타게 됐습니다.
        """
        self.bound.extend(getattr(t, "name", str(t)) for t in tools)
        return self

    async def ainvoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: A002
        self.prompts.append(list(input))
        return await super().ainvoke(input, *args, **kwargs)


def _app(db: str, server: _Server, *replies: str) -> FastAPI:
    """가짜 모델은 `app.state.spy`에 둡니다. 프로덕션 코드가 아는 자리가 아니라
    이 테스트가 프롬프트를 되읽으려고 잡아두는 자리입니다."""
    spy = _SpyModel(messages=iter([AIMessage(content=r) for r in replies]), prompts=[], bound=[])
    app = create_app(
        app_settings(db),
        build=compose_fake(chat_model=spy, server=httpx.MockTransport(server)),
    )
    app.state.spy = spy
    return app


async def _send(
    client: httpx.AsyncClient, message: str, chat_kind: str = "personal"
) -> list[dict[str, Any]]:
    """SSE 프레임을 이벤트 목록으로 되돌립니다."""
    events: list[dict[str, Any]] = []
    async with client.stream(
        "POST",
        f"/internal/v1/agent-chats/{CHAT_ID}/messages",
        json={
            "message": message,
            "scope": "note",
            "chatKind": chat_kind,
            "workspaceId": WORKSPACE_ID,
            "noteId": NOTE_ID,
            "requestedBy": "이민형",
            "toolCredentials": {"linear": CREDENTIAL},
        },
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        name = ""
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                events.append({"event": name, **json.loads(line.removeprefix("data: "))})
    return events


async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        yield client


async def test_스트림이_message_start로_열고_message_end로_닫는다(checkpoint_db: str) -> None:
    server = _Server()
    app = _app(checkpoint_db, server, "액션아이템은 배포 스크립트 수정입니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            events = await _send(client, "액션아이템만 알려 주세요")

    assert events[0]["event"] == "message_start"
    assert events[0]["chatId"] == CHAT_ID
    assert events[-1]["event"] == "message_end"
    tokens = "".join(e["delta"] for e in events if e["event"] == "token")
    assert tokens == "액션아이템은 배포 스크립트 수정입니다"
    assert events[-1]["content"] == tokens
    assert events[-1]["messageId"] == events[0]["messageId"]


async def test_checkpoint에_전사도_크리덴셜도_없다(checkpoint_db: str) -> None:
    """이 이슈에서 가장 값이 나가는 검사입니다. 둘 다 DB에 남으면 안 됩니다."""
    server = _Server()
    app = _app(checkpoint_db, server, "네 알겠습니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            await _send(client, "정리해 주세요")

    dump = _checkpoint_dump(checkpoint_db)

    assert "정리해 주세요".encode() in dump, (
        "유저 메시지가 안 남았습니다. 이게 없으면 아래 두 검사가 항상 참이라 무의미합니다"
    )
    assert CREDENTIAL.encode() not in dump, "크리덴셜이 checkpoint에 영속화됐습니다"
    assert TRANSCRIPT.encode() not in dump, "전사가 checkpoint에 중복 적재됐습니다"


async def test_2턴이_이어지고_턴마다_컨텍스트를_다시_당긴다(checkpoint_db: str) -> None:
    server = _Server()
    app = _app(checkpoint_db, server, "첫 번째 답입니다", "두 번째 답입니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            await _send(client, "첫 질문입니다")
            second = await _send(client, "두 번째 질문입니다")

    assert "".join(e["delta"] for e in second if e["event"] == "token") == "두 번째 답입니다"
    # 턴마다 다시 당겨야 진행 중 회의의 최신 전사가 반영됩니다
    assert len(server.calls) == 2

    # **이게 이 테스트의 본론입니다.** 두 번째 프롬프트에 첫 턴이 실려 있어야 이어진 것입니다.
    second_prompt = "".join(str(m.content) for m in app.state.spy.prompts[1])
    assert "첫 질문입니다" in second_prompt
    assert "첫 번째 답입니다" in second_prompt


async def test_컨텍스트_조회_실패는_error로_끝난다(checkpoint_db: str) -> None:
    """헤더가 이미 나간 뒤라 400을 못 돌려줍니다. `message_end`는 오지 않습니다."""
    server = _Server(status=500)
    app = _app(checkpoint_db, server, "안 불립니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            events = await _send(client, "정리해 주세요")

    assert events[0]["event"] == "message_start"
    assert events[-1]["event"] == "error"
    assert events[-1]["code"] == "CONTEXT_UNAVAILABLE"
    assert not any(e["event"] == "message_end" for e in events)


async def test_공유_챗봇은_meeting_profile로_돈다(checkpoint_db: str) -> None:
    """**`chatKind`가 profile을 가릅니다.** `scope=note`만으로는 안 갈립니다 — 공유 챗봇과
    노트 개인 챗봇이 둘 다 `note`로 옵니다.

    이 경로가 통합 테스트에 통째로 비어 있었습니다 (APP-291). `meeting`은 검색에서 현재
    노트를 빼므로 `note`와 다르게 돌아야 합니다.
    """
    server = _Server()
    app = _app(checkpoint_db, server, "진행 중인 회의 내용입니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            events = await _send(client, "지금까지 뭐가 정해졌나요", chat_kind="shared")

    assert events[-1]["event"] == "message_end"
    # `meeting`은 전사를 통째로 들고도 검색을 씁니다 — 다른 노트를 찾을 수 있어야 합니다.
    assert "transcripts_search" in set(app.state.spy.bound)


async def test_노트_개인_챗봇은_외부_연동만_바인딩한다(checkpoint_db: str) -> None:
    """**중복 걱정은 검색에만 해당합니다** (APP-291).

    이슈 생성은 컨텍스트와 무관해서 붙이고, 내부 검색은 그 노트를 이미 갖고 있어 뺍니다.
    """
    server = _Server()
    app = _app(checkpoint_db, server, "네 처리하겠습니다")

    async with app.router.lifespan_context(app):
        async for client in _client(app):
            await _send(client, "이 회의 내용으로 이슈 만들어 주세요")

    bound = set(app.state.spy.bound)
    assert any(name.startswith("linear_") for name in bound), f"외부 연동이 없습니다: {bound}"
    assert not bound & {"notes_list", "transcripts_search"}, f"내부 검색이 붙었습니다: {bound}"
