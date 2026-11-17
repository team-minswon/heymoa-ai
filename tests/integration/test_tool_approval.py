"""쓰기 도구 승인 흐름 — 실제 앱 + 실제 checkpointer.

**가장 값이 나가는 검사는 "승인 전 외부 호출 0회"입니다.** 이 게이트가 뚫리면
챗봇이 사용자 몰래 남의 트래커에 이슈를 만듭니다.

승인은 **다른 HTTP 요청**으로 들어옵니다. 1차 태스크는 승인 카드를 끝으로 이미 끝났으므로
둘은 겹치지 않습니다 — 읽고, 끝나고, 그다음에 승인을 보냅니다. 두 조각은 **같은 스트림 키**에
이어 쓰이고, 그 스트림 전체가 사용자가 본 한 턴입니다.
"""

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from langchain_core.messages import AIMessage, ToolCall
from sqlalchemy import Column, MetaData, Table, Text, create_engine, func, select, text

from heymoa.infrastructure.agent.chatbot.builder import REJECTION_PROMPT
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.presentation.dependencies import STATE_KEY
from tests.doubles.assembly import FakeEmbeddings
from tests.integration.conftest import (
    OUR_NOTE,
    ScriptedChatModel,
    _Server,
    chat_app,
    new_turn_id,
    turn_frames,
    written_frames,
)

CHAT_ID = "0K9APPROVAL01"
WORKSPACE_ID = "0WS0000000001"
MESSAGES = f"/internal/v1/agent-chats/{CHAT_ID}/messages"
STALE_APPROVAL_ID = "0K9STALE00001"
"""지금 멈춰 선 자리가 아닌 승인입니다. 지난 턴의 카드가 늦게 눌린 상황이 이 모양입니다."""

LINEAR_TOKEN = "linear-token-do-not-persist"  # noqa: S105 — 테스트용 더미입니다
GITHUB_TOKEN = "github-token"  # noqa: S105 — 테스트용 더미입니다


class _External:
    """Linear·GitHub 대역. **쓰기 호출 횟수가 이 파일의 핵심 assert입니다.**

    승인 카드 전에 이름을 읽는 조회(GraphQL query)는 세지 않습니다(APP-1057). 세는 것은 상태를 바꾸는
    호출(mutation, GitHub REST 의 POST)뿐입니다.
    """

    def __init__(self, status: int = 200, null_data: bool = False) -> None:
        self.calls: list[str] = []
        self.auth: list[str] = []
        self.bodies: list[dict[str, Any]] = []
        self.status = status
        # GraphQL이 request-level 에러에서 `data` 키를 `null` 값으로 실어 보내는 경로입니다.
        # `.get("data", {})`는 키가 있으면(값이 None이어도) 기본값을 안 씁니다 — 이걸 재현합니다.
        self.null_data = null_data

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body: dict[str, Any] = json.loads(request.content or b"{}")
        if "query" not in body or str(body["query"]).lstrip().startswith("mutation"):
            self.calls.append(str(request.url))
        self.auth.append(request.headers.get("Authorization", ""))
        if self.status != 200:
            return httpx.Response(self.status, json={})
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
        conn.execute(text("TRUNCATE checkpoint_writes, checkpoint_blobs, checkpoints"))
    engine.dispose()
    yield schema


def _call(name: str, args: dict[str, Any], call_id: str = "c1") -> AIMessage:
    return AIMessage(content="", tool_calls=[ToolCall(name=name, args=args, id=call_id)])


def _creating_model(rounds: int = 1) -> ScriptedChatModel:
    """`rounds`만큼 "핸드오프 → 생성 → 답" 대본을 반복합니다.

    **오케스트레이터는 도구를 직접 안 부릅니다.** provider로 넘기고, 그 안에서 쓰기
    도구가 불려야 승인 게이트가 그 앞에 섭니다. 대본이 한 단계 짧으면 승인 없이 끝납니다.

    **`c1`을 일부러 반복합니다.** codex가 지적한 시나리오가 "지난 턴도 `c1`,
    이번 턴도 `c1`"입니다. provider가 id를 재사용하거나 재시도로 같은 값이 옵니다.
    """
    replies: list[AIMessage] = []
    for _ in range(rounds):
        replies.append(
            _call("handoff_linear", {"intent": "issues", "task": "이슈를 만들어 주세요"})
        )
        replies.append(
            _call("linear_create_issue", {"team_id": "T1", "title": "배포 스크립트 수정"})
        )
        replies.append(AIMessage(content="처리했습니다"))
    return ScriptedChatModel(replies=replies, prompts=[], bound=[])


def _reading_then_creating_model() -> ScriptedChatModel:
    """1차 스트림에서 **회의록을 먼저 열고**, 그다음 쓰기 도구로 승인 앞에 섭니다.

    근거가 승인을 건너뛰고 살아남는지 보려면 **승인 전에 무언가를 읽어야** 합니다.
    """
    return ScriptedChatModel(
        replies=[
            _call("meeting_summary", {"note": "N1"}, call_id="r1"),
            _call("handoff_linear", {"intent": "issues", "task": "이슈를 만들어 주세요"}),
            _call("linear_create_issue", {"team_id": "T1", "title": "배포 스크립트 수정"}),
            AIMessage(content="처리했습니다"),
        ],
        prompts=[],
        bound=[],
    )


def _app(db: str, valkey_url: str, model: ScriptedChatModel, external: _External) -> Any:
    app = chat_app(
        db,
        model,
        valkey_url=valkey_url,
        embeddings=FakeEmbeddings(),
        server=httpx.MockTransport(_Server()),
        external=httpx.MockTransport(external),
    )
    # 대본 모델을 테스트가 되읽는 자리입니다. 프로덕션 코드는 이 키를 모릅니다.
    app.state.model = model
    return app


def _message(turn_id: str) -> dict[str, Any]:
    return {
        "message": "이거 Linear 이슈로 만들어 주세요",
        "workspaceId": WORKSPACE_ID,
        "turnId": turn_id,
        "toolCredentials": {"linear": LINEAR_TOKEN, "github": GITHUB_TOKEN},
    }


def _resume(decision: str, turn_id: str) -> dict[str, Any]:
    """**재개도 범위와 자격 증명을 다시 실어 옵니다.** 1차가 끝나서 붙잡아 둔 것이 없습니다.
    턴 id 도 같아야 같은 스트림에 이어 씁니다."""
    return {**_message(turn_id), "decision": decision}


def _approvals(approval_id: str) -> str:
    return f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{approval_id}/resolve"


async def _post(app: Any, path: str, payload: dict[str, Any]) -> httpx.Response:
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        return await client.post(path, json=payload)


async def _accepted(
    app: Any, path: str, payload: dict[str, Any], *, after: str | None = None
) -> list[dict[str, Any]]:
    """요청 하나를 `202` 로 접수시키고 그 턴의 스트림을 종료 프레임까지 읽습니다.

    재개는 `after` 에 카드의 entry id 를 줍니다 — server 가 그렇게 읽습니다.
    """
    response = await _post(app, path, payload)
    assert response.status_code == 202, f"접수되지 않았습니다: {response.status_code}"
    return await turn_frames(app, payload["turnId"], after=after)


def _pending(events: list[dict[str, Any]]) -> str:
    cards = [e for e in events if e["event"] == "tool_approval_request"]
    assert cards, f"승인 카드가 없습니다: {events}"
    return str(cards[0]["approvalId"])


async def _run(app: Any, decision: str | None, resume_app: Any = None) -> list[dict[str, Any]]:
    """질문 한 번, 그리고 승인이 있으면 재개 한 번. **같은 스트림을 끝까지 읽습니다.**

    재개는 `resume_app` 으로 보낼 수 있습니다 — 다른 인스턴스가 이어받는 자리입니다.
    """
    turn_id = new_turn_id()
    events = await _accepted(app, MESSAGES, _message(turn_id))
    if decision is None:
        return events
    return events + await _accepted(
        resume_app or app,
        _approvals(_pending(events)),
        _resume(decision, turn_id),
        after=events[-1]["id"],
    )


async def _events(
    db: str,
    valkey_url: str,
    *,
    decision: str | None = None,
    external: _External | None = None,
    model: ScriptedChatModel | None = None,
) -> tuple[list[dict[str, Any]], _External]:
    """앱을 세우고 한 턴을 끝까지 돌린 뒤 이벤트와 외부 호출 기록을 돌려줍니다."""
    external = external or _External()
    app = _app(db, valkey_url, model or _creating_model(), external)
    async with app.router.lifespan_context(app):
        return await _run(app, decision), external


def _seen(model: ScriptedChatModel) -> str:
    """모델이 받은 것 전부입니다.

    **순번을 안 씁니다.** 핸드오프가 끼면서 오케스트레이터와 provider의 호출이 섞여서,
    고정 번호는 흐름이 한 단계 바뀔 때마다 어긋납니다.
    """
    return "".join(str(m.content) for batch in model.prompts for m in batch)


async def test_승인_전에는_외부_호출이_0회다(approval_db: str, valkey_url: str) -> None:
    """**이 파일에서 가장 값이 나가는 검사입니다.**

    `interrupt()`가 도구 실행보다 뒤에 있으면 이미 이슈가 생긴 뒤에 승인을 묻게 됩니다.
    """
    events, external = await _events(approval_db, valkey_url, decision=None)

    kinds = [e["event"] for e in events]
    assert "tool_approval_request" in kinds
    assert external.calls == [], "승인 전에 외부 도구가 실행됐습니다"


async def test_승인이_안_오면_아무_일도_안_일어난다(approval_db: str, valkey_url: str) -> None:
    """**기다리다 거절로 넘기던 자리가 없어졌습니다.**

    승인 카드가 마지막 프레임이고 그대로 멈춰 있습니다. 사람이 안 돌아오면 실행은
    체크포인트에 굳은 채 남고, 그것을 치우는 것은 server의 만료입니다.
    """
    events, external = await _events(approval_db, valkey_url, decision=None)

    assert events[-1]["event"] == "tool_approval_request"
    assert not any(e["event"] == "tool_approval_resolved" for e in events)
    assert external.calls == []


async def test_승인하면_외부_도구가_정확히_한_번_돕니다(approval_db: str, valkey_url: str) -> None:
    """**승인이 실제로 도착하는 경로입니다.**

    이 테스트가 없으면 `resolve()`를 통째로 `return False`로 죽여도 전부 초록입니다 —
    나머지가 전부 타임아웃 경로만 보기 때문입니다.
    """
    events, external = await _events(approval_db, valkey_url, decision="APPROVED")

    resolved = next(e for e in events if e["event"] == "tool_approval_resolved")
    assert resolved["decision"] == "APPROVED"
    assert len(external.calls) == 1, f"외부 호출이 정확히 1회여야 합니다: {external.calls}"
    # **server가 raw 토큰을 주면 우리가 `Bearer`를 붙여야 합니다.** 안 붙이면 provider가
    # 401을 내서, 승인까지 받은 이슈 생성이 실패합니다. 대역이 200만 돌려주면 이게 안 잡힙니다.
    assert external.auth[0] == f"Bearer {LINEAR_TOKEN}"
    assert events[-1]["event"] == "message_end"


@pytest.mark.usefixtures("direct_tools")
async def test_승인_앞에서_읽은_근거가_재개_뒤에도_남는다(
    approval_db: str, valkey_url: str
) -> None:
    """★ **승인이 스트림을 가르면서 근거가 반으로 잘렸습니다.**

    1차에서 연 회의록은 그 스트림의 `AgentContext` 에만 남는데, 그 턴의 유일한
    `message_end` 는 **재개 쪽**입니다. 세션마다 근거를 새로 만들면 1차에서 본 것이
    통째로 사라집니다.

    범위 안 회의록은 재개 때 리트리버가 다시 담아 스스로 복구되지만, **도구가 연 것은
    그 도구가 다시 안 돌아** 복구되지 않습니다. 넓혔다는 알림이 정확히 그 부분이라
    (APP-482) 여기가 비면 사용자는 자기가 붙인 것만 봤다고 믿습니다.
    """
    events, _ = await _events(
        approval_db, valkey_url, decision="APPROVED", model=_reading_then_creating_model()
    )

    end = next(e for e in events if e["event"] == "message_end")
    assert OUR_NOTE in {ref["id"] for ref in end["refs"]}


@pytest.mark.usefixtures("direct_tools")
async def test_다른_runner_가_재개해도_근거가_남는다(approval_db: str, valkey_url: str) -> None:
    """★ **두 대에서 1차와 재개가 다른 프로세스일 수 있습니다.**

    근거를 프로세스 캐시에 두면 여기서 사라집니다. 그래프 state 에 있어야 checkpoint 를 읽는
    어느 인스턴스든 `refs` 에 세울 수 있습니다. 앱을 둘 세워 1차는 앞에서, 재개는 뒤에서 합니다.
    """
    external = _External()
    first = _app(approval_db, valkey_url, _reading_then_creating_model(), external)
    turn_id = new_turn_id()
    async with first.router.lifespan_context(first):
        card = (await _accepted(first, MESSAGES, _message(turn_id)))[-1]

    second = _app(approval_db, valkey_url, _reading_then_creating_model(), external)
    async with second.router.lifespan_context(second):
        events = await _accepted(
            second, _approvals(card["approvalId"]), _resume("APPROVED", turn_id), after=card["id"]
        )

    assert events[-1]["event"] == "message_end", events
    assert OUR_NOTE in {ref["id"] for ref in events[-1]["refs"]}


async def test_재개는_같은_스트림에_tool_approval_resolved_부터_이어_쓴다(
    approval_db: str, valkey_url: str
) -> None:
    """server 는 카드의 entry id 뒤부터 읽습니다. 다른 키에 쓰면 아무도 못 읽습니다."""
    events, _ = await _events(approval_db, valkey_url, decision="APPROVED")

    card = next(i for i, e in enumerate(events) if e["event"] == "tool_approval_request")
    assert events[card + 1]["event"] == "tool_approval_resolved"


async def test_승인하면_도구_이벤트가_짝을_이룬다(approval_db: str, valkey_url: str) -> None:
    """계약의 `tool_call_start` ↔ `tool_call_result`가 `toolCallId`로 짝을 이룹니다.

    이게 없으면 web은 도구가 돌았다는 사실도, 생성된 이슈의 링크도 못 받습니다.
    """
    events, _ = await _events(approval_db, valkey_url, decision="APPROVED")

    started = [e for e in events if e["event"] == "tool_call_start"]
    finished = [e for e in events if e["event"] == "tool_call_result"]
    assert len(started) == 1, f"tool_call_start가 없습니다: {[e['event'] for e in events]}"
    assert started[0]["tool"] == "linear.create_issue"
    assert finished[0]["toolCallId"] == started[0]["toolCallId"]
    assert finished[0]["status"] == "success"
    assert finished[0]["url"] == "http://x/1"


async def test_도구_401은_스트림을_안_끊는다(approval_db: str, valkey_url: str) -> None:
    """**계약이 못박은 경로입니다** — 401은 `error`가 아니라 `tool_call_result`로 갑니다."""
    events, _ = await _events(
        approval_db, valkey_url, decision="APPROVED", external=_External(status=401)
    )

    result = next(e for e in events if e["event"] == "tool_call_result")
    assert result["status"] == "error"
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)


async def test_거절하면_실행_없이_대화가_이어진다(approval_db: str, valkey_url: str) -> None:
    external = _External()
    model = _creating_model()
    app = _app(approval_db, valkey_url, model, external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision="REJECTED")

    resolved = next(e for e in events if e["event"] == "tool_approval_resolved")
    assert resolved["decision"] == "REJECTED"
    assert events[-1]["event"] == "message_end"
    assert external.calls == []
    # 모델이 승인 거절 본문을 보고 답을 이어갑니다. 문구는 프롬프트가 갖습니다.
    rejection = load_policies().prompt_fallbacks[REJECTION_PROMPT].splitlines()[0]
    assert rejection in _seen(model)


async def test_멈춰_선_적이_없으면_404이고_스트림에_아무것도_없다(
    approval_db: str, valkey_url: str
) -> None:
    """**`202` 전에 판정합니다.** 태스크가 만들어졌으면 스트림에 무언가 쓰였을 것입니다."""
    app = _app(approval_db, valkey_url, _creating_model(), _External())
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        response = await _post(app, _approvals(STALE_APPROVAL_ID), _resume("APPROVED", turn_id))
        await getattr(app.state, STATE_KEY).turns.drain()
        frames = await written_frames(app, turn_id)

    assert (response.status_code, frames) == (404, [])


async def test_조회_도구는_승인_없이_실행된다(approval_db: str, valkey_url: str) -> None:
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
    app = _app(approval_db, valkey_url, model, external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision=None)

    assert not any("approval" in e["event"] for e in events)
    assert events[-1]["event"] == "message_end"


async def test_checkpoint에_외부_토큰이_없다(approval_db: str, valkey_url: str) -> None:
    """`toolCredentials`가 `runtime.context`로만 흐르는지 실제 행으로 봅니다."""
    app = _app(approval_db, valkey_url, _creating_model(), _External())

    async with app.router.lifespan_context(app):
        await _run(app, decision=None)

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


async def test_다른_승인_id로는_재개도_외부_호출도_없다(approval_db: str, valkey_url: str) -> None:
    """**`approvalId`가 지금 멈춰 선 자리와 다르면 뚫립니다.**

    지난 턴의 카드가 늦게 눌렸을 때 그대로 재개하면, 사용자가 지금 카드를 보지도 않았는데
    쓰기 도구가 돕니다. 더 나쁜 것은 멈춰 있지도 않은 자리에 답을 던지는 경우입니다 —
    마지막으로 굳은 지점부터 **다시 실행**되어 승인 없는 외부 쓰기가 나갑니다.

    턴마다 id가 다른 것 자체는 `unit/.../test_approval_ids.py`가 봅니다.
    """
    external = _External()
    app = _app(approval_db, valkey_url, _creating_model(), external)

    turn_id = new_turn_id()
    async with app.router.lifespan_context(app):
        events = await _accepted(app, MESSAGES, _message(turn_id))
        pending = _pending(events)
        response = await _post(app, _approvals(STALE_APPROVAL_ID), _resume("APPROVED", turn_id))

    assert pending != STALE_APPROVAL_ID
    assert response.status_code == 404, "남의 승인 id가 멈춰 선 실행을 풀었습니다"
    assert external.calls == [], "재개가 실행을 다시 굴렸습니다"


def _listing_then_creating_model() -> ScriptedChatModel:
    """핸드오프한 뒤, provider가 조회 도구를 먼저 부르고 그 결과의 id로 이슈를 만듭니다."""
    return ScriptedChatModel(
        replies=[
            _call("handoff_linear", {"intent": "issues", "task": "이슈 작업"}, "h1"),
            _call("linear_list_teams", {}, "l1"),
            _call("linear_create_issue", {"team_id": "T1", "title": "배포 스크립트 수정"}),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_팀_조회는_승인_없이_실행되고_생성으로_이어진다(
    approval_db: str, valkey_url: str
) -> None:
    """**팀 id를 사용자에게 되묻지 않는 경로입니다.**

    조회 도구가 승인 게이트에 걸리면 여기서 멈추고, 결과가 프롬프트에 안 실리면
    모델이 team_id를 지어냅니다.
    """
    external = _External()
    app = _app(approval_db, valkey_url, _listing_then_creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision="APPROVED")

    model: ScriptedChatModel = app.state.model
    assert "App" in _seen(model), "팀 목록이 프롬프트에 없습니다"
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


async def test_조회_결과의_UUID는_summary에_없고_모델에게는_간다(
    approval_db: str, valkey_url: str
) -> None:
    """codex 2회차 지적 — `linear_list_teams`가 돌려준 UUID가 SSE summary로 새면 안 됩니다.

    모델은 다음 도구 호출(`linear_create_issue`의 `team_id`)에 UUID가 그대로 필요해서
    `ToolMessage`(=모델 프롬프트)에는 남아야 하고, 사용자에게 나가는 `tool_call_result`
    이벤트에서만 빠져야 합니다 — spec 성공 기준 "UUID를 사용자에게 노출하지 않는다".
    """
    app = _app(approval_db, valkey_url, _listing_then_creating_model(), _ExternalUuidTeam())

    async with app.router.lifespan_context(app):
        events = await _run(app, decision="APPROVED")

    results = [e for e in events if e["event"] == "tool_call_result"]
    assert results, "tool_call_result 이벤트가 없습니다"
    for result in results:
        assert UUID_TEAM_ID not in json.dumps(result), (
            f"summary에 UUID가 그대로 나갔습니다: {result}"
        )

    model: ScriptedChatModel = app.state.model
    prompt_text = _seen(model)
    assert UUID_TEAM_ID in prompt_text, "모델이 받는 ToolMessage에서 UUID가 빠졌습니다"


def _listing_team_options_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            _call("handoff_linear", {"intent": "issues", "task": "이슈 작업"}, "h1"),
            _call("linear_list_team_options", {"team_id": "T1"}, "p1"),
            AIMessage(content="HeyMoa MVP 개발 프로젝트가 있습니다"),
        ],
        prompts=[],
    )


async def test_팀_옵션_조회는_승인_없이_실행된다(approval_db: str, valkey_url: str) -> None:
    """프로젝트도 팀과 같은 규칙입니다 — 하나면 자동, 여럿이면 이름으로 묻습니다."""
    external = _External()
    app = _app(approval_db, valkey_url, _listing_team_options_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision=None)

    model: ScriptedChatModel = app.state.model
    assert "HeyMoa MVP 개발" in _seen(model)
    assert not any(e["event"] == "tool_approval_request" for e in events), (
        "조회는 승인 대상이 아닙니다"
    )
    assert events[-1]["event"] == "message_end"


async def test_팀_옵션_조회의_data가_null이어도_스트림을_안_끊는다(
    approval_db: str, valkey_url: str
) -> None:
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
    app = _app(approval_db, valkey_url, _listing_team_options_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision=None)

    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)

    model: ScriptedChatModel = app.state.model
    tool_output = _seen(model)
    # 오류가 빈 목록으로 둔갑했다면 이 문구 대신 "찾은 항목이 없습니다"류 메시지가 왔을
    # 것입니다 — 실제 Linear 오류 문구가 왔는지 하나로 두 경우를 함께 잡습니다.
    assert "Argument Validation Error" in tool_output, "Linear가 준 오류 내용이 빠졌습니다"


def _creating_with_project_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            _call("handoff_linear", {"intent": "issues", "task": "이슈 작업"}, "h1"),
            _call(
                "linear_create_issue",
                {"team_id": "T1", "project_id": "P1", "title": "배포 스크립트 수정"},
            ),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_프로젝트를_지정하면_생성_요청에_실린다(approval_db: str, valkey_url: str) -> None:
    """`projectId`를 안 실으면 이슈가 팀 백로그에 프로젝트 없이 떨어집니다."""
    external = _External()
    app = _app(approval_db, valkey_url, _creating_with_project_model(), external)

    async with app.router.lifespan_context(app):
        await _run(app, decision="APPROVED")

    created = next(b for b in external.bodies if "issueCreate" in str(b.get("query", "")))
    assert created["variables"]["projectId"] == "P1"
    assert created["variables"]["teamId"] == "T1"


async def test_생성_실패가_조회_실패로_보이지_않는다(approval_db: str, valkey_url: str) -> None:
    """codex 5회차 지적 — `_linear_data`는 조회 도구 셋과 `linear_create_issue`가 함께 씁니다.

    승인 뒤 팀·프로젝트가 삭제되는 등으로 `issueCreate`가 `errors`를 돌려주면, 문구가
    "조회"로 고정돼 있으면 사용자가 이슈가 안 만들어진 것을 조회 장애로 오인합니다.
    """
    external = _External(null_data=True)
    app = _app(approval_db, valkey_url, _creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, decision="APPROVED")

    result = next(e for e in events if e["event"] == "tool_call_result")
    assert result["status"] == "error"
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)

    model: ScriptedChatModel = app.state.model
    tool_output = _seen(model)
    assert "요청에 실패했습니다" in tool_output
    assert "조회에 실패했습니다" not in tool_output


async def test_승인된_외부_쓰기는_임대상실_뒤에도_완료되고_체크포인트는_거절됩니다(
    approval_db: str, valkey_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """외부 제공자의 완료 기록과 AI 체크포인트를 별개의 트랜잭션으로 검증합니다."""
    import asyncio
    from dataclasses import replace
    from uuid import uuid4

    import redis.asyncio as valkey

    from heymoa.application.dto.turn_lease import CURRENT_TURN_LEASE, TurnLease
    from heymoa.domain.exceptions import DomainError
    from heymoa.infrastructure.observability.database import OtelTransactionMetrics
    from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
    from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
    from heymoa.infrastructure.persistence.valkey.turn_lock import writer_key
    from tests.doubles import assembly

    policies = load_policies()
    # 첫 턴이 그래프를 컴파일하는 동안 갱신이 못 돌아도 임대가 남을 만큼 둡니다.
    monkeypatch.setattr(
        assembly,
        "load_policies",
        lambda: replace(
            policies,
            turn_lock=policies.turn_lock.model_copy(
                update={"hold_seconds": 1.5, "renew_seconds": 0.25}
            ),
        ),
    )
    engine = create_engine(approval_db)
    table = Table(
        f"app882_external_receipts_{uuid4().hex}",
        MetaData(),
        Column("completed", Text, nullable=False),
    )
    table.create(engine)
    entered, release = asyncio.Event(), asyncio.Event()
    leases: list[TurnLease] = []
    external = _External()

    async def write(request: httpx.Request) -> httpx.Response:
        if not str(json.loads(request.content).get("query", "")).lstrip().startswith("mutation"):
            return external(request)  # 승인 카드 전의 이름 읽기입니다
        lease = CURRENT_TURN_LEASE.get()
        if lease is None:
            raise AssertionError("승인 쓰기에 실제 실행 임대가 없습니다")
        leases.append(lease)
        entered.set()
        await release.wait()
        # 외부 제공자의 독립 DB입니다. AI checkpoint 트랜잭션 훅을 공유하지 않습니다.
        with engine.begin() as conn:
            conn.execute(table.insert().values(completed="APP-1 completed"))
        return external(request)

    app = _app(approval_db, valkey_url, _creating_model(), write)  # type: ignore[arg-type]
    client = valkey.Redis.from_url(valkey_url, decode_responses=True)
    try:
        async with app.router.lifespan_context(app):
            turn = new_turn_id()
            pending = await _accepted(app, MESSAGES, _message(turn))
            await _post(app, _approvals(_pending(pending)), _resume("APPROVED", turn))
            async with asyncio.timeout(2):
                await entered.wait()
            await client.set(writer_key(turn), "new-writer", px=1000)
            async with asyncio.timeout(2):
                while not leases[0].lost:  # noqa: ASYNC110 — 실제 Valkey renewal이 임대를 취소합니다.
                    await asyncio.sleep(0.01)
            release.set()
            await getattr(app.state, STATE_KEY).turns.drain()
            context = CURRENT_TURN_LEASE.set(leases[0])
            try:
                saver = PgCheckpointSaver(TransactionRunner(engine, OtelTransactionMetrics()))
                with pytest.raises(DomainError):
                    await saver.aput_writes(
                        {
                            "configurable": {
                                "thread_id": CHAT_ID,
                                "checkpoint_ns": "",
                                "checkpoint_id": "late",
                            }
                        },
                        [("log", "late-receipt")],
                        "late-task",
                    )
            finally:
                CURRENT_TURN_LEASE.reset(context)
            with engine.connect() as conn:
                assert (
                    conn.scalar(select(func.count()).select_from(table)),
                    len(external.calls),
                ) == (1, 1)
    finally:
        release.set()
        await client.aclose()
        table.drop(engine)
        engine.dispose()
