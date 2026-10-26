"""채팅 턴 — 실제 앱 + 실제 Postgres checkpointer + 실제 Valkey 스트림.

이 파일이 이 이슈의 진짜 검증점입니다. 셋을 봅니다.

1. **checkpoint 행에 전사도 크리덴셜도 없다** — 단위 테스트로는 못 봅니다. 실제로 DB에 씁니다
2. **2턴이 이어진다** — checkpointer가 붙어 있어야만 참입니다
3. **매 턴 컨텍스트를 다시 당긴다** — 진행 중 회의 스냅숏 갱신의 근거입니다

LLM은 가짜, heymoa-server는 `MockTransport`입니다. 진짜인 것은 앱과 DB와 스트림입니다.
응답은 `202` 이고 프레임은 스트림에서 되읽습니다 — server 의 리더가 하는 일과 같습니다.
"""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, text

from heymoa.infrastructure.rendering import notes
from tests.factories.policies import PHRASES
from tests.integration.conftest import chat_app, new_turn_id, notes_body, summary_body, turn_frames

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
        # 목록은 목록으로 답해야 범위의 회의록이 워크스페이스 안으로 읽힙니다. 노트 본문으로
        # 답하면 목록이 비어 범위가 워크스페이스 밖으로 걸리고 컨텍스트를 안 당깁니다.
        if request.url.path.endswith("/notes"):
            return httpx.Response(200, json=notes_body([NOTE_ID]))
        if request.url.path.endswith("/meeting-review/summary"):
            return httpx.Response(200, json=summary_body())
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
        """**무엇이 바인딩됐는지만 적어둡니다.** 부모는 여기서 `NotImplementedError`를 냅니다."""
        self.bound.extend(getattr(t, "name", str(t)) for t in tools)
        return self

    async def ainvoke(self, input: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: A002
        self.prompts.append(list(input))
        return await super().ainvoke(input, *args, **kwargs)


def _app(db: str, valkey_url: str, server: _Server, *replies: str) -> FastAPI:
    """가짜 모델은 `app.state.spy`에 둡니다. 프로덕션 코드가 아는 자리가 아니라
    이 테스트가 프롬프트를 되읽으려고 잡아두는 자리입니다."""
    spy = _SpyModel(messages=iter([AIMessage(content=r) for r in replies]), prompts=[], bound=[])
    app = chat_app(db, model=spy, valkey_url=valkey_url, server=httpx.MockTransport(server))
    app.state.spy = spy
    return app


async def _send(app: FastAPI, message: str) -> list[dict[str, Any]]:
    """턴 하나를 보내고 그 스트림을 종료 프레임까지 읽습니다."""
    turn_id = new_turn_id()
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        response = await client.post(
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": message,
                "workspaceId": WORKSPACE_ID,
                "noteIds": [NOTE_ID],
                "requestedBy": "이민형",
                "turnId": turn_id,
                "toolCredentials": {"linear": CREDENTIAL},
            },
        )
    assert response.status_code == 202, response.text
    return await turn_frames(app, turn_id)


async def test_스트림이_message_start로_열고_message_end로_닫는다(
    checkpoint_db: str, valkey_url: str
) -> None:
    app = _app(checkpoint_db, valkey_url, _Server(), "액션아이템은 배포 스크립트 수정입니다")

    async with app.router.lifespan_context(app):
        events = await _send(app, "액션아이템만 알려 주세요")

    assert events[0]["event"] == "message_start"
    assert events[0]["chatId"] == CHAT_ID
    assert events[-1]["event"] == "message_end"
    tokens = "".join(e["delta"] for e in events if e["event"] == "token")
    assert tokens == "액션아이템은 배포 스크립트 수정입니다"
    assert events[-1]["content"] == tokens
    assert events[-1]["messageId"] == events[0]["messageId"]


async def test_checkpoint에_전사도_크리덴셜도_없다(checkpoint_db: str, valkey_url: str) -> None:
    """이 이슈에서 가장 값이 나가는 검사입니다. 둘 다 DB에 남으면 안 됩니다."""
    app = _app(checkpoint_db, valkey_url, _Server(), "네 알겠습니다")

    async with app.router.lifespan_context(app):
        await _send(app, "정리해 주세요")

    dump = _checkpoint_dump(checkpoint_db)

    assert "정리해 주세요".encode() in dump, (
        "유저 메시지가 안 남았습니다. 이게 없으면 아래 두 검사가 항상 참이라 무의미합니다"
    )
    assert CREDENTIAL.encode() not in dump, "크리덴셜이 checkpoint에 영속화됐습니다"
    assert TRANSCRIPT.encode() not in dump, "전사가 checkpoint에 중복 적재됐습니다"


async def test_2턴이_이어지고_턴마다_컨텍스트를_다시_당긴다(
    checkpoint_db: str, valkey_url: str
) -> None:
    server = _Server()
    app = _app(checkpoint_db, valkey_url, server, "첫 번째 답입니다", "두 번째 답입니다")

    async with app.router.lifespan_context(app):
        await _send(app, "첫 질문입니다")
        second = await _send(app, "두 번째 질문입니다")

    assert "".join(e["delta"] for e in second if e["event"] == "token") == "두 번째 답입니다"
    # 턴마다 목록과 저장 요약을 다시 읽고 전사·명제 피드는 미리 읽지 않습니다.
    paths = [request.url.path.split("/")[-1] for request in server.calls]
    assert paths == [
        "notes",
        "summary",
        "notes",
        "summary",
    ]

    # **이게 이 테스트의 본론입니다.** 두 번째 프롬프트에 첫 턴이 실려 있어야 이어진 것입니다.
    second_prompt = "".join(str(m.content) for m in app.state.spy.prompts[1])
    assert "첫 질문입니다" in second_prompt
    assert "첫 번째 답입니다" in second_prompt


async def test_둘째_턴의_refs_에_첫_턴의_근거가_안_섞인다(
    checkpoint_db: str, valkey_url: str
) -> None:
    """근거가 그래프 state 에 남게 되면서 턴이 바뀔 때 비워야 합니다. 안 비우면 대화가 길수록
    `refs` 가 계속 자랍니다."""
    app = _app(checkpoint_db, valkey_url, _Server(), "첫 번째 답입니다", "두 번째 답입니다")

    async with app.router.lifespan_context(app):
        first = await _send(app, "첫 질문입니다")
        second = await _send(app, "두 번째 질문입니다")

    assert [ref["id"] for ref in first[-1]["refs"]] == [NOTE_ID]
    assert [ref["id"] for ref in second[-1]["refs"]] == [NOTE_ID]


async def test_컨텍스트_조회_실패에도_자료_실패를_싣고_message_end까지_간다(
    checkpoint_db: str, valkey_url: str
) -> None:
    """목록을 끝내 못 읽어도 본문은 묻지 않고 Agent가 가진 다른 자료로 답합니다."""
    server = _Server(status=500)
    app = _app(checkpoint_db, valkey_url, server, "확인 가능한 자료로 답합니다")

    async with app.router.lifespan_context(app):
        events = await _send(app, "정리해 주세요")

    prompt = "".join(str(message.content) for message in app.state.spy.prompts[0])
    assert (
        events[0]["event"],
        events[-1]["event"],
        events[-1]["content"],
        notes.index_unavailable(PHRASES) in prompt,
        [request.url.path for request in server.calls],
    ) == (
        "message_start",
        "message_end",
        "확인 가능한 자료로 답합니다",
        True,
        [f"/internal/v1/workspaces/{WORKSPACE_ID}/notes"] * 3,
    )


@pytest.mark.usefixtures("direct_tools")
async def test_범위가_붙어도_전사_검색은_붙는다(checkpoint_db: str, valkey_url: str) -> None:
    """**여기서 한 번 되돌렸습니다.**

    예전 `whole_note`는 전사까지 통째로 실어서 검색이 그 노트를 또 찾으면 근거가 두 벌이
    됐고, 그래서 범위 노트를 검색에서 뺐습니다. `Scoped`는 **요약만** 싣습니다 —
    빼 버리면 그 회의의 전사에 닿을 길이 아예 없어집니다.

    이제 **검색 경계가 곧 턴의 범위**이고, 그래서 범위가 붙어도 전사 검색이 함께 붙습니다.
    외부 연동은 그대로 핸드오프로만 붙습니다 — 실제 `linear_*`는 provider 안에서 붙어야
    승인 게이트가 그 앞에 섭니다.
    """
    app = _app(checkpoint_db, valkey_url, _Server(), "네 처리하겠습니다")

    async with app.router.lifespan_context(app):
        await _send(app, "이 회의 내용으로 이슈 만들어 주세요")

    bound = set(app.state.spy.bound)
    assert any(name.startswith("handoff_") for name in bound), f"외부 연동이 없습니다: {bound}"
    assert "transcripts_search" in bound, f"전사 검색이 안 붙었습니다: {bound}"
