"""도구 루프 — 실제 Postgres + pgvector + 실제 그래프.

셋을 봅니다.

1. **다른 워크스페이스 노트가 검색에 안 잡힙니다** — 이 이슈에서 가장 되돌리기 비싼 자리입니다
2. **도구 출력이 토큰으로 안 샙니다** — `stream_mode="messages"`가 `tools` 노드도 흘립니다
3. "검색 → 답변"이 실제로 이어집니다

`GenericFakeChatModel`은 **스트리밍에서 `tool_calls`를 잃어서** 도구 루프가 아예 안 돕니다.
그래서 대본대로 답하는 `ScriptedChatModel`을 씁니다.
"""

import json
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolCall
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import create_engine, text

from heymoa_ai.domain.entities.analysis import TranscriptSegment
from heymoa_ai.infrastructure.analysis.embedding import OpenAIEmbedder
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import create_engine as create_async_engine
from heymoa_ai.infrastructure.db import create_session_factory
from heymoa_ai.infrastructure.store.embeddings import DIMENSIONS, PgEmbeddingStore
from heymoa_ai.presentation.app import create_app

CHAT_ID = "0K9GVJT2C4Q2A"
WORKSPACE_ID = "0WS0000000001"
OUR_NOTE = "0NOTE00000001"
OTHER_NOTE = "0NOTE99999999"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"
OTHER_TEXT = "남의 워크스페이스에서 결제 모듈 얘기를 했습니다"


class ScriptedChatModel(BaseChatModel):
    """대본대로 답합니다.

    도구 호출은 `tool_call_chunks`로 흘리고, 텍스트는 세 글자씩 쪼갭니다.
    `GenericFakeChatModel`이 스트리밍에서 `tool_calls`를 잃어서 직접 만듭니다.
    """

    replies: list[AIMessage] = []
    calls: int = 0
    prompts: list[list[BaseMessage]] = []

    bound: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        """무엇이 바인딩됐는지만 적어둡니다. 무엇을 부를지는 대본이 정합니다."""
        self.bound.extend(getattr(t, "name", str(t)) for t in tools)
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("스트리밍만 씁니다")

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self.prompts.append(list(messages))
        reply = self.replies[self.calls]
        object.__setattr__(self, "calls", self.calls + 1)
        if reply.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content=reply.content,
                    tool_call_chunks=[
                        {
                            "name": call["name"],
                            "args": json.dumps(call["args"]),
                            "id": call["id"],
                            "index": 0,
                        }
                        for call in reply.tool_calls
                    ],
                )
            )
            return
        body = str(reply.content)
        for i in range(0, len(body), 3):
            yield ChatGenerationChunk(message=AIMessageChunk(content=body[i : i + 3]))


class _FakeEmbeddings:
    """질문과 문서를 같은 규칙으로 벡터화합니다.

    "결제"가 들어간 텍스트만 첫 차원을 1로 둬서, 검색이 그것을 위로 올립니다.
    """

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        head = 1.0 if "결제" in text else 0.0
        return [head, 1.0, *([0.0] * (DIMENSIONS - 2))]


def _notes_body(note_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "success": True,
        "data": {
            "notes": [
                {
                    "noteId": n,
                    "title": f"회의 {n[-1]}",
                    "meetingStatus": "ENDED",
                    "createdAt": "2026-07-22T00:00:00Z",
                    "hasAnalysis": True,
                }
                for n in note_ids
            ]
        },
        "error": None,
    }


class _Server:
    """**우리 워크스페이스에는 `OUR_NOTE`만 있습니다.** `OTHER_NOTE`는 DB에는 있지만
    목록에 없어서 검색 필터에서 빠져야 합니다."""

    def __init__(self, note_ids: Sequence[str] = (OUR_NOTE,)) -> None:
        self.note_ids = list(note_ids)
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if "/workspaces/" in request.url.path:
            return httpx.Response(200, json=_notes_body(self.note_ids))
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": OUR_NOTE,
                    "title": "스프린트 회의",
                    "meetingStatus": "ENDED",
                    "transcript": [{"text": OUR_TEXT, "startMs": 120000}],
                    "analysis": None,
                },
                "error": None,
            },
        )


@pytest.fixture
def tools_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_embeddings"))
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS checkpoint_migrations CASCADE"))
    engine.dispose()
    yield schema


@pytest.fixture
async def seeded(tools_db: str) -> AsyncIterator[str]:
    """두 워크스페이스의 전사를 심습니다. 하나는 우리 것, 하나는 남의 것입니다."""
    engine = create_async_engine(Settings(database_url=tools_db))
    store = PgEmbeddingStore(create_session_factory(engine))
    embedder = OpenAIEmbedder(_FakeEmbeddings(), store)
    for note_id, body in ((OUR_NOTE, OUR_TEXT), (OTHER_NOTE, OTHER_TEXT)):
        await embedder.embed(
            note_id, (TranscriptSegment(text=body, start_ms=120000, end_ms=125000),)
        )
    await engine.dispose()
    yield tools_db


def _app(db: str, server: _Server, model: ScriptedChatModel) -> Any:
    app = create_app(
        Settings(
            database_url=db,
            heymoa_server_base_url="http://server",
            internal_token="internal-token",  # type: ignore[arg-type]  # noqa: S106
            openai_api_key="sk-test",  # type: ignore[arg-type]
        )
    )
    app.state.server_transport_override = httpx.MockTransport(server)
    app.state.chat_model_override = model
    app.state.embeddings_override = _FakeEmbeddings()
    return app


async def _send(app: Any, message: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        async with client.stream(
            "POST",
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": message,
                "scope": "workspace",
                "chatKind": "personal",
                "workspaceId": WORKSPACE_ID,
                "requestedBy": "이민형",
                "toolCredentials": {},
            },
        ) as response:
            assert response.status_code == 200
            name = ""
            async for line in response.aiter_lines():
                if line.startswith("event: "):
                    name = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    events.append({"event": name, **json.loads(line.removeprefix("data: "))})
    return events


def _searching_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="transcripts.search", args={"query": "결제 모듈 리팩터링"}, id="c1"
                    )
                ],
            ),
            AIMessage(content="결제 모듈 리팩터링은 다음 스프린트에 들어갑니다"),
        ],
        prompts=[],
    )


async def test_검색해서_답까지_이어진다(seeded: str) -> None:
    server, model = _Server(), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 모듈 리팩터링 얘기 언제 나왔어요?")

    assert events[0]["event"] == "message_start"
    assert events[-1]["event"] == "message_end"
    assert events[-1]["content"] == "결제 모듈 리팩터링은 다음 스프린트에 들어갑니다"
    # 두 번째 프롬프트에 도구 결과가 실려야 "검색 → 답변"이 이어진 것입니다
    assert OUR_TEXT in "".join(str(m.content) for m in model.prompts[1])


async def test_다른_워크스페이스_전사는_안_잡힌다(seeded: str) -> None:
    """**이 이슈에서 가장 되돌리기 비싼 자리입니다.**

    `OTHER_NOTE`는 DB에 있고 질문과도 관련 있지만, 목록에 없어서 `note_id IN (…)`에서
    빠져야 합니다. 필터가 없으면 남의 회의 내용이 그대로 답에 실립니다.
    """
    server, model = _Server(note_ids=[OUR_NOTE]), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert OUR_TEXT in tool_output
    assert OTHER_TEXT not in tool_output, "남의 워크스페이스 전사가 샜습니다"


async def test_도구_출력이_토큰으로_안_샌다(seeded: str) -> None:
    """`stream_mode="messages"`는 `tools` 노드의 출력도 흘립니다.

    APP-76의 `_text_of`가 `AIMessageChunk`만 통과시켜 막고 있는데, **그 필터가 사라지면
    도구 결과가 유저 화면에 그대로 뜹니다.** 여기가 그걸 지키는 자리입니다.
    """
    server, model = _Server(), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 얘기 있었나요?")

    streamed = "".join(e["delta"] for e in events if e["event"] == "token")
    assert streamed == "결제 모듈 리팩터링은 다음 스프린트에 들어갑니다"
    assert OUR_TEXT not in streamed, "도구 출력이 토큰으로 샜습니다"


async def test_노트가_없는_워크스페이스도_안_터진다(seeded: str) -> None:
    """`note_id IN ()`은 SQL 문법 오류입니다. 목록이 비면 DB를 아예 안 쳐야 합니다."""
    server, model = _Server(note_ids=[]), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 얘기 있었나요?")

    assert events[-1]["event"] == "message_end"
    assert "노트가 없습니다" in "".join(str(m.content) for m in model.prompts[1])


def _reading_model(note_id: str) -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="notes.read", args={"note_id": note_id}, id="c1")],
            ),
            AIMessage(content="확인했습니다"),
        ],
        prompts=[],
    )


async def test_남의_워크스페이스_노트는_못_읽는다(seeded: str) -> None:
    """**계약상 server가 이걸 막을 수 없습니다.**

    `getInternalNoteContext`의 파라미터는 `noteId`와 내부 토큰 둘뿐이라 server는 호출자
    워크스페이스를 모릅니다 — 404를 낼 수가 없습니다. 여기서 안 막으면 유저가 메시지에
    남의 노트 id를 적는 것만으로 그 회의 전사가 통째로 프롬프트에 실립니다.
    """
    server = _Server(note_ids=[OUR_NOTE])
    model = _reading_model(OTHER_NOTE)
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        await _send(app, f"{OTHER_NOTE} 이 회의 요약해 주세요")

    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert OTHER_TEXT not in tool_output, "남의 워크스페이스 노트를 읽었습니다"
    assert "이 워크스페이스에 없습니다" in tool_output


async def test_note_profile은_도구를_불러도_실행되지_않는다(seeded: str) -> None:
    """**바인딩과 실행이 같은 집합을 봐야 합니다.**

    `ToolNode`에 도구를 통째로 달아두면 `bind_tools`를 안 한 profile에서도 모델이
    이름을 지어내 부르면 실행됩니다. APP-79에서 `kind="write"`가 들어오면 이 경로가
    그대로 승인 게이트 우회로가 됩니다.
    """
    server = _Server()
    model = _reading_model(OUR_NOTE)
    app = _app(seeded, server, model)

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        async with app.router.lifespan_context(app):
            async with client.stream(
                "POST",
                f"/internal/v1/agent-chats/{CHAT_ID}/messages",
                json={
                    "message": "이 노트 읽어 주세요",
                    "scope": "note",
                    "noteId": OUR_NOTE,
                    "workspaceId": WORKSPACE_ID,
                },
            ) as response:
                assert response.status_code == 200
                async for _ in response.aiter_lines():
                    pass

    assert model.bound == [], "note profile인데 도구가 바인딩됐습니다"
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "not a valid tool" in tool_output.lower(), "안 붙인 도구가 실행됐습니다"


async def test_긴_전사를_읽어도_프롬프트가_무한히_안_커진다(seeded: str) -> None:
    """**도구 결과는 checkpoint에 영속화됩니다.** 도구 루프를 쓰는 이상 피할 수 없어서,
    대신 크기를 막습니다. 안 막으면 긴 회의 하나를 읽는 것만으로 그 chat의 모든 후속 턴
    프롬프트가 영원히 커집니다."""
    from heymoa_ai.infrastructure.chat.tools.notes import MAX_TRANSCRIPT_CHARS

    long_line = "아주 긴 발화입니다 " * 2000
    server = _Server()
    server_long = server.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        response = server_long(request)
        if "/workspaces/" in request.url.path:
            return response
        body = response.json()
        body["data"]["transcript"] = [{"text": long_line, "startMs": 0}]
        return httpx.Response(200, json=body)

    model = _reading_model(OUR_NOTE)
    app = _app(seeded, server, model)
    app.state.server_transport_override = httpx.MockTransport(handler)

    async with app.router.lifespan_context(app):
        await _send(app, f"{OUR_NOTE} 요약해 주세요")

    tool_output = next(
        str(m.content) for m in model.prompts[1] if type(m).__name__ == "ToolMessage"
    )
    assert len(tool_output) < MAX_TRANSCRIPT_CHARS + 500
    assert "앞부분만" in tool_output
