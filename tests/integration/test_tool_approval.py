"""쓰기 도구 승인 흐름 — 실제 앱 + 실제 checkpointer.

**가장 값이 나가는 검사는 "승인 전 외부 호출 0회"입니다.** 이 게이트가 뚫리면
챗봇이 유저 몰래 남의 트래커에 이슈를 만듭니다.

승인은 **다른 HTTP 요청**으로 들어옵니다. 그래서 SSE를 읽는 태스크와 승인을 보내는
태스크를 따로 돌립니다 — 한 태스크로는 이 구조 자체를 못 봅니다.
"""

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from langchain_core.messages import AIMessage, ToolCall
from sqlalchemy import create_engine, text

from conftest import ScriptedChatModel, _FakeEmbeddings, _Server
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

CHAT_ID = "0K9APPROVAL01"
WORKSPACE_ID = "0WS0000000001"
LINEAR_TOKEN = "linear-token-do-not-persist"  # noqa: S105 — 테스트용 더미입니다


class _External:
    """Linear·GitHub 대역. **호출 횟수가 이 파일의 핵심 assert입니다.**"""

    def __init__(self, status: int = 200) -> None:
        self.calls: list[str] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        if self.status != 200:
            return httpx.Response(self.status, json={})
        return httpx.Response(
            200,
            json={"data": {"issueCreate": {"issue": {"identifier": "APP-1", "url": "http://x/1"}}}},
        )


@pytest.fixture
def approval_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS checkpoint_migrations CASCADE"))
    engine.dispose()
    yield schema


def _creating_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear.create_issue",
                        args={"team_id": "T1", "title": "배포 스크립트 수정"},
                        id="c1",
                    )
                ],
            ),
            AIMessage(content="처리했습니다"),
        ],
        prompts=[],
        bound=[],
    )


def _app(db: str, model: ScriptedChatModel, external: _External) -> Any:
    app = create_app(
        Settings(
            database_url=db,
            heymoa_server_base_url="http://server",
            internal_token="internal-token",  # type: ignore[arg-type]  # noqa: S106
            openai_api_key="sk-test",  # type: ignore[arg-type]
            # 승인이 안 오는 경로를 테스트가 300초 기다릴 수는 없습니다.
            approval_timeout_seconds=0.3,
        )
    )
    app.state.server_transport_override = httpx.MockTransport(_Server())
    app.state.chat_model_override = model
    app.state.embeddings_override = _FakeEmbeddings()
    app.state.external_transport_override = httpx.MockTransport(external)
    return app


async def _run(app: Any, client_timeout: float, decision: str | None) -> list[dict[str, Any]]:
    """SSE를 읽으면서, 승인 이벤트가 오면 **다른 요청으로** 결정을 보냅니다."""
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://ai", timeout=client_timeout
    ) as client:
        async with client.stream(
            "POST",
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": "이거 Linear 이슈로 만들어 주세요",
                "scope": "workspace",
                "workspaceId": WORKSPACE_ID,
                "toolCredentials": {"linear": LINEAR_TOKEN},
            },
        ) as response:
            assert response.status_code == 200
            name = ""
            async for line in response.aiter_lines():
                if line.startswith("event: "):
                    name = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    event = {"event": name, **json.loads(line.removeprefix("data: "))}
                    events.append(event)
                    if event["event"] == "tool_approval_request" and decision:
                        await client.post(
                            f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{event['approvalId']}",
                            json={"decision": decision},
                        )
    return events


async def test_승인_전에는_외부_호출이_0회다(approval_db: str) -> None:
    """**이 파일에서 가장 값이 나가는 검사입니다.**

    `interrupt()`가 도구 실행보다 뒤에 있으면 이미 이슈가 생긴 뒤에 승인을 묻게 됩니다.
    """
    external = _External()
    app = _app(approval_db, _creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    kinds = [e["event"] for e in events]
    assert "tool_approval_request" in kinds
    assert external.calls == [], "승인 전에 외부 도구가 실행됐습니다"


async def test_타임아웃은_거절이고_message_end로_끝난다(approval_db: str) -> None:
    """**`error`가 아닙니다.** 계약이 그렇게 정했습니다."""
    external = _External()
    app = _app(approval_db, _creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    resolved = next(e for e in events if e["event"] == "tool_approval_resolved")
    assert resolved["decision"] == "REJECTED"
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)
    assert external.calls == []


async def test_거절하면_실행_없이_대화가_이어진다(approval_db: str) -> None:
    external = _External()
    model = _creating_model()
    app = _app(approval_db, model, external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="REJECTED")

    assert events[-1]["event"] == "message_end"
    assert external.calls == []
    # 모델이 거절을 보고 답을 이어갑니다
    assert "거절" in "".join(str(m.content) for m in model.prompts[1])


async def test_없는_approvalId는_404다(approval_db: str) -> None:
    app = _app(approval_db, _creating_model(), _External())

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://ai"
        ) as client:
            response = await client.post(
                f"/internal/v1/agent-chats/{CHAT_ID}/approvals/없는id",
                json={"decision": "APPROVED"},
            )

    assert response.status_code == 404


async def test_조회_도구는_승인_없이_실행된다(approval_db: str) -> None:
    """`kind="read"`는 게이트를 안 탑니다. 승인 이벤트가 아예 안 나와야 합니다."""
    external = _External()
    model = ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="notes.list", args={}, id="c1")],
            ),
            AIMessage(content="노트를 확인했습니다"),
        ],
        prompts=[],
        bound=[],
    )
    app = _app(approval_db, model, external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    assert not any("approval" in e["event"] for e in events)
    assert events[-1]["event"] == "message_end"


async def test_checkpoint에_외부_토큰이_없다(approval_db: str) -> None:
    """`toolCredentials`가 `runtime.context`로만 흐르는지 실제 행으로 봅니다."""
    app = _app(approval_db, _creating_model(), _External())

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision=None)

    chunks: list[bytes] = []
    engine = create_engine(approval_db)
    with engine.begin() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            for row in conn.execute(text(f"SELECT * FROM {table}")):  # noqa: S608 — 상수입니다
                for cell in row:
                    chunks.append(
                        bytes(cell) if isinstance(cell, memoryview | bytes) else str(cell).encode()
                    )
    engine.dispose()

    assert LINEAR_TOKEN.encode() not in b"".join(chunks)


async def test_동시에_두_턴이_안_겹친다() -> None:
    """`chatId` 잠금이 승인 대기 중에도 유지되는지 봅니다.

    승인이 오래 걸리는 동안 두 번째 메시지가 들어오면, 잠금이 없으면 같은 checkpoint를
    두 실행이 같이 씁니다.
    """
    from heymoa_ai.application.use_cases.send_chat_message import SendChatMessage
    from heymoa_ai.domain.entities.chat import ChatTurn, TurnFinished

    order: list[str] = []

    class _Slow:
        async def stream(self, turn: ChatTurn) -> Any:
            order.append(f"start:{turn.message}")
            await asyncio.sleep(0.05)
            order.append(f"end:{turn.message}")
            yield TurnFinished(message_id="m", content="")

    send = SendChatMessage(_Slow())

    async def run(message: str) -> None:
        async for _ in send(
            ChatTurn(chat_id=CHAT_ID, message=message, scope="workspace", workspace_id=WORKSPACE_ID)
        ):
            pass

    await asyncio.gather(run("첫째"), run("둘째"))

    assert order in (
        ["start:첫째", "end:첫째", "start:둘째", "end:둘째"],
        ["start:둘째", "end:둘째", "start:첫째", "end:첫째"],
    ), f"두 턴이 겹쳤습니다: {order}"
