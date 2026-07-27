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
GITHUB_TOKEN = "github-token"  # noqa: S105 — 테스트용 더미입니다


class _External:
    """Linear·GitHub 대역. **호출 횟수가 이 파일의 핵심 assert입니다.**"""

    def __init__(self, status: int = 200, null_data: bool = False) -> None:
        self.calls: list[str] = []
        self.auth: list[str] = []
        self.bodies: list[dict[str, Any]] = []
        self.params: list[dict[str, str]] = []
        self.status = status
        # GraphQL이 request-level 에러에서 `data` 키를 `null` 값으로 실어 보내는 경로입니다.
        # `.get("data", {})`는 키가 있으면(값이 None이어도) 기본값을 안 씁니다 — 이걸 재현합니다.
        self.null_data = null_data

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        self.auth.append(request.headers.get("Authorization", ""))
        if self.status != 200:
            return httpx.Response(self.status, json={})
        if request.method == "GET":
            self.params.append(dict(request.url.params))
            # 실제 GitHub `/user/repos`가 `affiliation=organization_member`일 때 개인 레포를
            # 빼고 돌려주는 동작을 흉내냅니다 — 안 그러면 이 대역은 도구가 파라미터를 실제로
            # 실었는지와 무관하게 항상 같은 목록을 돌려줘서, 실어야 할 때 안 실어도 테스트가
            # 안 빨개집니다.
            repos = [
                {"full_name": "team-minswon/heymoa-ai"},
                {"full_name": "team-minswon/heymoa-server"},
                {"full_name": "wldnjs8022/private-memo"},
            ]
            if request.url.params.get("affiliation") == "organization_member":
                repos = [r for r in repos if not r["full_name"].startswith("wldnjs8022/")]
            return httpx.Response(200, json=repos)
        body: dict[str, Any] = json.loads(request.content or b"{}")
        self.bodies.append(body)
        if self.null_data:
            return httpx.Response(
                200, json={"errors": [{"message": "Argument Validation Error"}], "data": None}
            )
        query = str(body.get("query", ""))
        # 검사어 "projects"와 "teams"는 지금 안 겹칩니다. 프로젝트 쿼리에는
        # 단수 team만 있기 때문입니다. 하지만 검사어를 단수로 바꾸면 겹치니 주의합니다.
        if "projects" in query:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "team": {
                            "projects": {
                                "nodes": [
                                    {"id": "P1", "name": "HeyMoa MVP 개발", "state": "started"}
                                ]
                            }
                        }
                    }
                },
            )
        if "teams" in query:
            return httpx.Response(
                200,
                json={"data": {"teams": {"nodes": [{"id": "T1", "key": "APP", "name": "App"}]}}},
            )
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


def _creating_model(rounds: int = 1) -> ScriptedChatModel:
    """`rounds`만큼 "도구 호출 → 답" 대본을 반복합니다.

    턴 하나가 대본 둘을 씁니다 (도구 호출 하나, 마무리 답 하나).
    """
    replies: list[AIMessage] = []
    for _ in range(rounds):
        replies.append(
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear_create_issue",
                        args={"team_id": "T1", "title": "배포 스크립트 수정"},
                        # **id를 일부러 반복합니다.** codex가 지적한 시나리오가
                        # "지난 턴도 `c1`, 이번 턴도 `c1`"입니다. provider가 id를
                        # 재사용하거나 재시도로 같은 값이 오면 실제로 이렇게 됩니다.
                        id="c1",
                    )
                ],
            )
        )
        replies.append(AIMessage(content="처리했습니다"))
    return ScriptedChatModel(replies=replies, prompts=[], bound=[])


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
    """SSE를 읽는 태스크와 승인을 보내는 태스크를 **따로** 돌립니다.

    **`ASGITransport`가 스트림을 통째로 버퍼링합니다** — 확인했습니다 (0.6초에 여러 이벤트가
    한꺼번에). 그래서 SSE를 읽으면서 그 안에서 승인을 보내면 **이미 턴이 끝난 뒤**라
    404를 받고, 그러면 이 파일 전체가 타임아웃 경로만 보게 됩니다.

    승인 대기 중인 id는 레지스트리의 `pending`에서 봅니다.
    """
    events: list[dict[str, Any]] = []
    sent: list[int] = []

    async def read() -> None:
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
                    "toolCredentials": {"linear": LINEAR_TOKEN, "github": GITHUB_TOKEN},
                },
            ) as response:
                assert response.status_code == 200
                name = ""
                async for line in response.aiter_lines():
                    if line.startswith("event: "):
                        name = line.removeprefix("event: ")
                    elif line.startswith("data: "):
                        events.append({"event": name, **json.loads(line.removeprefix("data: "))})

    async def approve() -> None:
        if decision is None:
            return
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://ai", timeout=client_timeout
        ) as client:
            for _ in range(400):
                for approval_id in app.state.approvals.pending:
                    response = await client.post(
                        f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{approval_id}",
                        json={"decision": decision},
                    )
                    sent.append(response.status_code)
                if sent:
                    return
                await asyncio.sleep(0.01)

    await asyncio.gather(read(), approve())
    if decision is not None:
        assert sent == [204], f"승인이 레지스트리에 안 닿았습니다: {sent}"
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


async def test_승인하면_외부_도구가_정확히_한_번_돕니다(approval_db: str) -> None:
    """**승인이 실제로 도착하는 경로입니다.**

    이 테스트가 없으면 `resolve()`를 통째로 `return False`로 죽여도 전부 초록입니다 —
    나머지가 전부 타임아웃 경로만 보기 때문입니다.
    """
    external = _External()
    app = _app(approval_db, _creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    resolved = next(e for e in events if e["event"] == "tool_approval_resolved")
    assert resolved["decision"] == "APPROVED"
    assert len(external.calls) == 1, f"외부 호출이 정확히 1회여야 합니다: {external.calls}"
    # **server가 raw 토큰을 주면 우리가 `Bearer`를 붙여야 합니다.** 안 붙이면 provider가
    # 401을 내서, 승인까지 받은 이슈 생성이 실패합니다. 대역이 200만 돌려주면 이게 안 잡힙니다.
    assert external.auth[0] == f"Bearer {LINEAR_TOKEN}"
    assert events[-1]["event"] == "message_end"


async def test_승인하면_도구_이벤트가_짝을_이룬다(approval_db: str) -> None:
    """계약의 `tool_call_start` ↔ `tool_call_result`가 `toolCallId`로 짝을 이룹니다.

    이게 없으면 web은 도구가 돌았다는 사실도, 생성된 이슈의 링크도 못 받습니다.
    """
    app = _app(approval_db, _creating_model(), _External())

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    started = [e for e in events if e["event"] == "tool_call_start"]
    finished = [e for e in events if e["event"] == "tool_call_result"]
    assert len(started) == 1, f"tool_call_start가 없습니다: {[e['event'] for e in events]}"
    assert started[0]["tool"] == "linear.create_issue"
    assert finished[0]["toolCallId"] == started[0]["toolCallId"]
    assert finished[0]["status"] == "success"
    assert finished[0]["url"] == "http://x/1"


async def test_도구_401은_스트림을_안_끊는다(approval_db: str) -> None:
    """**계약이 못박은 경로입니다** — 401은 `error`가 아니라 `tool_call_result`로 갑니다."""
    app = _app(approval_db, _creating_model(), _External(status=401))

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    result = next(e for e in events if e["event"] == "tool_call_result")
    assert result["status"] == "error"
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)


async def test_거절하면_실행_없이_대화가_이어진다(approval_db: str) -> None:
    external = _External()
    model = _creating_model()
    app = _app(approval_db, model, external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="REJECTED")

    resolved = next(e for e in events if e["event"] == "tool_approval_resolved")
    assert resolved["decision"] == "REJECTED"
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
                tool_calls=[ToolCall(name="notes_list", args={}, id="c1")],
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


async def test_지난_턴의_승인_카드는_현재_대기를_못_푼다(approval_db: str) -> None:
    """**`approvalId`가 tool_call id면 뚫립니다.**

    같은 chat에서 지난 턴의 카드가 늦게 눌렸을 때 id가 겹치면 현재 대기가 그 승인으로
    풀립니다 — 유저가 지금 카드를 보지도 않았는데 쓰기 도구가 돕니다.
    """
    external = _External()
    app = _app(approval_db, _creating_model(rounds=2), external)

    async with app.router.lifespan_context(app):
        first = await _run(app, client_timeout=10, decision=None)  # 타임아웃으로 끝냅니다
        stale = next(e for e in first if e["event"] == "tool_approval_request")["approvalId"]

        second_ids: list[str] = []

        async def watch() -> None:
            for _ in range(400):
                if ids := app.state.approvals.pending:
                    second_ids.extend(ids)
                    return
                await asyncio.sleep(0.01)

        async def send_stale() -> None:
            await watch()
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app), base_url="http://ai"
            ) as client:
                response = await client.post(
                    f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{stale}",
                    json={"decision": "APPROVED"},
                )
                assert response.status_code == 404, "지난 턴 카드가 현재 대기를 풀었습니다"

        await asyncio.gather(_run(app, client_timeout=10, decision=None), send_stale())

    assert second_ids and second_ids[0] != stale, "턴마다 approvalId가 달라야 합니다"
    assert external.calls == []


def _listing_then_creating_model() -> ScriptedChatModel:
    """조회 도구를 먼저 부르고, 그 결과의 id로 이슈를 만드는 대본입니다."""
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="", tool_calls=[ToolCall(name="linear_list_teams", args={}, id="l1")]
            ),
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear_create_issue",
                        args={"team_id": "T1", "title": "배포 스크립트 수정"},
                        id="c1",
                    )
                ],
            ),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_팀_조회는_승인_없이_실행되고_생성으로_이어진다(approval_db: str) -> None:
    """**팀 id를 사용자에게 되묻지 않는 경로입니다.**

    조회 도구가 승인 게이트에 걸리면 여기서 멈추고, 결과가 프롬프트에 안 실리면
    모델이 team_id를 지어냅니다.
    """
    external = _External()
    app = _app(approval_db, _listing_then_creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    model: ScriptedChatModel = app.state.chat_model_override
    assert "App" in "".join(str(m.content) for m in model.prompts[1]), (
        "팀 목록이 프롬프트에 없습니다"
    )
    assert any(e["event"] == "tool_approval_request" for e in events), (
        "생성은 여전히 승인 대상입니다"
    )
    assert events[-1]["event"] == "message_end"


UUID_TEAM_ID = "d64901ac-1111-4a2b-8c3d-000000000099"
"""실제 Linear team id의 형태(UUID)입니다. `_External`의 `T1`은 짧은 대역값이라 이
UUID 가림 검사에는 안 맞아서 이 값을 따로 씁니다."""


class _ExternalUuidTeam(_External):
    """`_External`과 같은 흐름이지만 팀 id를 실제 Linear처럼 UUID 형태로 돌려줍니다."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        self.auth.append(request.headers.get("Authorization", ""))
        body: dict[str, Any] = json.loads(request.content or b"{}")
        self.bodies.append(body)
        query = str(body.get("query", ""))
        if "teams" in query:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "teams": {"nodes": [{"id": UUID_TEAM_ID, "key": "APP", "name": "App"}]}
                    }
                },
            )
        return httpx.Response(
            200,
            json={"data": {"issueCreate": {"issue": {"identifier": "APP-1", "url": "http://x/1"}}}},
        )


async def test_조회_결과의_UUID는_summary에_없고_모델에게는_간다(approval_db: str) -> None:
    """codex 2회차 지적 — `linear_list_teams`가 돌려준 UUID가 SSE summary로 새면 안 됩니다.

    모델은 다음 도구 호출(`linear_create_issue`의 `team_id`)에 UUID가 그대로 필요해서
    `ToolMessage`(=모델 프롬프트)에는 남아야 하고, 사용자에게 나가는 `tool_call_result`
    이벤트에서만 빠져야 합니다 — spec 성공 기준 "UUID를 사용자에게 노출하지 않는다".
    """
    app = _app(approval_db, _listing_then_creating_model(), _ExternalUuidTeam())

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    results = [e for e in events if e["event"] == "tool_call_result"]
    assert results, "tool_call_result 이벤트가 없습니다"
    for result in results:
        assert UUID_TEAM_ID not in json.dumps(result), (
            f"summary에 UUID가 그대로 나갔습니다: {result}"
        )

    model: ScriptedChatModel = app.state.chat_model_override
    prompt_text = "".join(str(m.content) for m in model.prompts[1])
    assert UUID_TEAM_ID in prompt_text, "모델이 받는 ToolMessage에서 UUID가 빠졌습니다"


def _listing_projects_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="linear_list_projects", args={"team_id": "T1"}, id="p1")],
            ),
            AIMessage(content="HeyMoa MVP 개발 프로젝트가 있습니다"),
        ],
        prompts=[],
    )


async def test_프로젝트_조회는_승인_없이_실행된다(approval_db: str) -> None:
    """프로젝트도 팀과 같은 규칙입니다 — 하나면 자동, 여럿이면 이름으로 묻습니다."""
    external = _External()
    app = _app(approval_db, _listing_projects_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    assert "HeyMoa MVP 개발" in "".join(str(m.content) for m in model.prompts[1])
    assert not any(e["event"] == "tool_approval_request" for e in events), (
        "조회는 승인 대상이 아닙니다"
    )
    assert events[-1]["event"] == "message_end"


async def test_프로젝트_조회의_data가_null이어도_스트림을_안_끊는다(approval_db: str) -> None:
    """**GraphQL이 request-level 에러에서 `data`를 `null`로 실어 보내는 경로입니다.**

    `body.get("data", {})`는 키가 있으면 값이 `None`이어도 기본값을 안 써서 `.get("team")`이
    `AttributeError`를 냅니다. `_post`의 try/except 밖(응답을 이미 파싱한 뒤)이라 안 잡히고
    `ToolNode`가 다시 던져서 턴이 죽습니다. `team_id`에 잘못된 값(예: UUID 대신 팀 키)이
    들어가면 Linear가 실제로 이 형태로 답합니다.

    **스트림이 안 끊기는 것만으로는 부족합니다.** `errors`를 무시하고 `data`를 빈 딕셔너리로
    치환하면 스트림은 안 끊기지만 모델은 "그 팀에는 프로젝트가 없습니다"라는 **거짓 응답**을
    받습니다 — 이슈 생성 흐름에서 프로젝트가 조용히 생략됩니다. 모델에게 실제로 간 도구
    결과가 빈 목록이 아니라 오류 문구인지 확인합니다.
    """
    external = _External(null_data=True)
    app = _app(approval_db, _listing_projects_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)

    model: ScriptedChatModel = app.state.chat_model_override
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "프로젝트가 없습니다" not in tool_output, "GraphQL 오류가 빈 목록으로 둔갑했습니다"
    assert "Argument Validation Error" in tool_output, "Linear가 준 오류 내용이 빠졌습니다"


def _creating_with_project_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear_create_issue",
                        args={"team_id": "T1", "project_id": "P1", "title": "배포 스크립트 수정"},
                        id="c1",
                    )
                ],
            ),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_프로젝트를_지정하면_생성_요청에_실린다(approval_db: str) -> None:
    """`projectId`를 안 실으면 이슈가 팀 백로그에 프로젝트 없이 떨어집니다."""
    external = _External()
    app = _app(approval_db, _creating_with_project_model(), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision="APPROVED")

    created = next(b for b in external.bodies if "issueCreate" in str(b.get("query", "")))
    assert created["variables"]["projectId"] == "P1"
    assert created["variables"]["teamId"] == "T1"


async def test_프로젝트를_안_지정하면_null이_나간다(approval_db: str) -> None:
    """프로젝트 없이 만드는 것은 정상 경로입니다. 빈 문자열이 아니라 null이어야 합니다."""
    external = _External()
    app = _app(approval_db, _creating_model(), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision="APPROVED")

    created = next(b for b in external.bodies if "issueCreate" in str(b.get("query", "")))
    assert created["variables"]["projectId"] is None


def _listing_repos_model(query: str) -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="github_list_repos", args={"query": query}, id="g1")],
            ),
            AIMessage(content="레포를 확인했습니다"),
        ],
        prompts=[],
    )


async def test_레포_검색어가_목록을_좁힌다(approval_db: str) -> None:
    """`repo` scope라 개인 레포까지 다 나옵니다. 검색어가 그것을 걸러야 합니다.

    검색어가 있을 때는 사용자가 이름을 직접 지목한 것이라, `affiliation` 없이 접근
    가능한 전체에서 이름으로 찾습니다.
    """
    external = _External()
    app = _app(approval_db, _listing_repos_model("heymoa-server"), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "team-minswon/heymoa-server" in tool_output
    assert "private-memo" not in tool_output, "검색어가 목록을 안 좁혔습니다"
    assert "affiliation" not in external.params[-1], "검색어가 있는데 affiliation을 실었습니다"


async def test_검색어가_없으면_조직_레포만_돌려준다(approval_db: str) -> None:
    """codex 3회차 지적 — 빈 조회가 연결한 사람의 개인 레포까지 공유 대화 checkpoint에 남겼습니다.

    연동 토큰은 연결한 사람 개인 것이라, 빈 조회는 `affiliation=organization_member`로
    좁혀서 조직 레포만 돌려줘야 합니다. 이름을 몰라 개인 레포를 찾으려면 `query`로 직접
    지목해야 합니다(위 테스트).
    """
    external = _External()
    app = _app(approval_db, _listing_repos_model(""), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "team-minswon/heymoa-ai" in tool_output
    assert "private-memo" not in tool_output, "빈 조회에 개인 레포가 남았습니다"
    assert external.params[-1].get("affiliation") == "organization_member", (
        "빈 조회인데 affiliation을 안 실었습니다"
    )


async def test_레포_조회_401도_스트림을_안_끊는다(approval_db: str) -> None:
    """`_get`이 `_post`와 같은 401 규약을 지켜야 합니다. 예외를 올리면 턴이 죽습니다."""
    external = _External(status=401)
    app = _app(approval_db, _listing_repos_model(""), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    assert "다시 연결해 주세요" in "".join(str(m.content) for m in model.prompts[1])
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)
