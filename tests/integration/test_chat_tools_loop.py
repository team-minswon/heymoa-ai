"""도구 루프 — 실제 Postgres + pgvector + 실제 그래프.

셋을 봅니다.

1. **다른 워크스페이스 노트가 검색에 안 잡힙니다** — 이 이슈에서 가장 되돌리기 비싼 자리입니다
2. **도구 출력이 토큰으로 안 샙니다** — `stream_mode="messages"`가 `tools` 노드도 흘립니다
3. "검색 → 답변"이 실제로 이어집니다

`GenericFakeChatModel`은 **스트리밍에서 `tool_calls`를 잃어서** 도구 루프가 아예 안 돕니다.
그래서 대본대로 답하는 `ScriptedChatModel`을 씁니다.
"""

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from langchain_core.messages import AIMessage, ToolCall
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.infrastructure.agent.chatbot.branches.refusal import REFUSED
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgTranscriptIndex
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import FakeEmbeddings
from tests.factories.policies import POOL, RENDERING
from tests.integration.conftest import (
    ScriptedChatModel,
    _Server,
    chat_app,
)

CHAT_ID = "0K9GVJT2C4Q2A"
WORKSPACE_ID = "0WS0000000001"
EMBEDDING = load_policies().gateway.embedding
INDEXING = load_policies().indexing

OUR_NOTE = "0NOTE00000001"
OTHER_NOTE = "0NOTE99999999"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"
OTHER_TEXT = "남의 워크스페이스에서 결제 모듈 얘기를 했습니다"
LINEAR_TOKEN = "linear-token"  # noqa: S105 — 테스트용 더미입니다
"""도구를 **바인딩만** 하는 데 쓰는 값입니다. 실행되는 도구가 없어 실제 호출은 안 나갑니다."""


@pytest.fixture
def tools_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS checkpoint_migrations CASCADE"))
    engine.dispose()
    yield schema


@pytest.fixture
async def seeded(tools_db: str) -> AsyncIterator[str]:
    """두 워크스페이스의 전사를 심습니다. 하나는 우리 것, 하나는 남의 것입니다."""
    engine = create_async_engine(tools_db, POOL)
    store = PgTranscriptIndex(create_session_factory(engine), FakeEmbeddings())
    index = TranscriptIndexingService(
        store, TiktokenMeasure(EMBEDDING.model), INDEXING.max_chunk_size
    )
    for note_id, body in ((OUR_NOTE, OUR_TEXT), (OTHER_NOTE, OTHER_TEXT)):
        await index.index_transcript(
            note_id,
            Transcript(
                segments=(
                    TranscriptSegment(
                        segment_id=parse_tsid("01JSEG0120000"),
                        text=body,
                        start_ms=120000,
                        end_ms=125000,
                    ),
                )
            ),
        )
    await engine.dispose()
    yield tools_db


def _app(
    db: str,
    server: _Server,
    model: ScriptedChatModel,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Any:
    return chat_app(
        db,
        model=model,
        embeddings=FakeEmbeddings(),
        server=transport or httpx.MockTransport(server),
    )


async def _send(app: Any, message: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        async with client.stream(
            "POST",
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": message,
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
                        name="transcripts_search", args={"query": "결제 모듈 리팩터링"}, id="c1"
                    )
                ],
            ),
            AIMessage(content="결제 모듈 리팩터링은 다음 스프린트에 들어갑니다"),
        ],
        prompts=[],
    )


def _seen(model: ScriptedChatModel) -> str:
    """모델이 받은 것 전부입니다.

    **순번을 안 씁니다.** 핸드오프가 끼면서 오케스트레이터와 provider의 호출이 섞여서,
    고정 번호는 흐름이 한 단계 바뀔 때마다 어긋납니다.
    """
    return "".join(str(m.content) for batch in model.prompts for m in batch)


async def test_검색해서_답까지_이어진다(seeded: str) -> None:
    server, model = _Server(), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 모듈 리팩터링 얘기 언제 나왔어요?")

    assert events[0]["event"] == "message_start"
    assert events[-1]["event"] == "message_end"
    assert events[-1]["content"] == "결제 모듈 리팩터링은 다음 스프린트에 들어갑니다"
    # 두 번째 프롬프트에 도구 결과가 실려야 "검색 → 답변"이 이어진 것입니다
    assert OUR_TEXT in _seen(model)


async def test_다른_워크스페이스_전사는_안_잡힌다(seeded: str) -> None:
    """**이 이슈에서 가장 되돌리기 비싼 자리입니다.**

    `OTHER_NOTE`는 DB에 있고 질문과도 관련 있지만, 목록에 없어서 `note_id IN (…)`에서
    빠져야 합니다. 필터가 없으면 남의 회의 내용이 그대로 답에 실립니다.
    """
    server, model = _Server(note_ids=[OUR_NOTE]), _searching_model()
    app = _app(seeded, server, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    tool_output = _seen(model)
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
    assert "노트가 없습니다" in _seen(model)


def _reading_model(note_id: str) -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="notes_read", args={"note_id": note_id}, id="c1")],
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

    tool_output = _seen(model)
    assert OTHER_TEXT not in tool_output, "남의 워크스페이스 노트를 읽었습니다"
    assert "이 워크스페이스에 없습니다" in tool_output


async def test_바인딩_안_된_도구는_실행되지_않는다(seeded: str) -> None:
    """**바인딩과 실행이 같은 집합을 봐야 합니다.**

    `ToolNode`에 도구를 통째로 달아두면 바인딩 안 된 이름을 모델이 지어내 불러도 실행되고,
    그 경로가 APP-79 승인 게이트의 우회로입니다.

    **자격을 실어 보냅니다** (APP-293). 자격이 없으면 `tools_for`가 외부 연동을 전부 걸러
    바인딩이 비고, 그러면 이 테스트는 경계가 아니라 자격 없음을 확인하게 됩니다.

    프로필이 하나로 접히면서 **겨누는 도구를 바꿨습니다.** 예전에는 `note` 프로필이
    안 갖던 `notes_read`를 불렀는데 지금은 그게 붙습니다. 오케스트레이터에 끝까지 안 붙는
    것은 `linear_*` 자신입니다 — 그건 provider 안에서만 붙고, 그래야 승인 게이트가
    그 앞에 섭니다.
    """
    server = _Server()
    model = ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="linear_create_issue", args={"title": "우회"}, id="c1")],
            ),
            AIMessage(content="확인했습니다"),
        ],
        prompts=[],
    )
    app = _app(seeded, server, model)

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        async with app.router.lifespan_context(app):
            async with client.stream(
                "POST",
                f"/internal/v1/agent-chats/{CHAT_ID}/messages",
                json={
                    "message": "이 노트 읽어 주세요",
                    "noteIds": [OUR_NOTE],
                    "workspaceId": WORKSPACE_ID,
                    "toolCredentials": {"linear": LINEAR_TOKEN},
                },
            ) as response:
                assert response.status_code == 200
                async for _ in response.aiter_lines():
                    pass

    # 외부 연동이 실제로 붙은 상태라야 "안 붙인 것만 거절된다"를 확인하는 것이 됩니다.
    bound = set(model.bound)
    # 오케스트레이터에는 핸드오프만 붙습니다. `linear_*`는 provider 안에서 붙습니다.
    assert any(name.startswith("handoff_") for name in bound), f"외부 연동이 안 붙었습니다: {bound}"
    tool_output = _seen(model)
    # 거절 문구는 `branches/refusal.py`가 갖습니다. 여기 베껴 적으면 문구를 고칠 때 갈라집니다.
    assert REFUSED.split("{")[0] in tool_output, f"안 붙인 도구가 실행됐습니다: {bound}"


async def test_긴_전사를_읽어도_프롬프트가_무한히_안_커진다(seeded: str) -> None:
    """**도구 결과는 checkpoint에 영속화됩니다.** 도구 루프를 쓰는 이상 피할 수 없어서,
    대신 크기를 막습니다. 안 막으면 긴 회의 하나를 읽는 것만으로 그 chat의 모든 후속 턴
    프롬프트가 영원히 커집니다."""
    long_line = "아주 긴 발화입니다 " * 2000
    server = _Server()

    def handler(request: httpx.Request) -> httpx.Response:
        response: httpx.Response = server(request)
        if "/workspaces/" in request.url.path:
            return response
        body = response.json()
        body["data"]["transcript"] = [{"text": long_line, "startMs": 0}]
        return httpx.Response(200, json=body)

    model = _reading_model(OUR_NOTE)
    app = _app(seeded, server, model, transport=httpx.MockTransport(handler))

    async with app.router.lifespan_context(app):
        await _send(app, f"{OUR_NOTE} 요약해 주세요")

    tool_output = next(
        str(m.content)
        for batch in model.prompts
        for m in batch
        if type(m).__name__ == "ToolMessage"
    )
    assert len(tool_output) < RENDERING.note_chars + 500
    assert "앞부분만" in tool_output
