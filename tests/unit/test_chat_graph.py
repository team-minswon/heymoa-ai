"""채팅 그래프 — profile 선택 · 컨텍스트 조립 · 이벤트 순서.

checkpointer 없이 돕니다. checkpoint에 무엇이 남는지는 통합 테스트가 봅니다.
"""

from typing import Any

import httpx
import openai
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.messages.tool import ToolCall

from heymoa_ai.chat.adapters import approval_gate
from heymoa_ai.chat.adapters import events as chat_events
from heymoa_ai.chat.adapters.context import NoteIndex, WholeNote
from heymoa_ai.chat.adapters.graph import LangGraphChatAgent
from heymoa_ai.chat.adapters.profiles import PROFILES, select_profile
from heymoa_ai.chat.adapters.server.client import HttpContextClient
from heymoa_ai.chat.adapters.tools.result import ToolResult, success
from heymoa_ai.chat.domain.entities import (
    ChatTurn,
    TextDelta,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.platform.llm.graph_runtime import GraphRuntime
from heymoa_ai.platform.llm.prompts import ResolvedPrompt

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
    agent = LangGraphChatAgent(GraphRuntime(_model("안녕하세요 반갑습니다")), _client(_route))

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
        GraphRuntime(_model("안 불립니다")), _client(lambda _: httpx.Response(500, json={}))
    )

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[0], TurnStarted)
    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "CONTEXT_UNAVAILABLE"
    assert not any(isinstance(e, TurnFinished) for e in events)


async def test_LLM_장애는_다른_코드로_끝난다() -> None:
    """server가 "AI가 죽었나"와 "내가 안 줬나"를 로그에서 갈라 봅니다."""

    class Broken:
        def bind_tools(self, tools: object, *args: object, **kwargs: object) -> "Broken":
            return self

        async def ainvoke(self, *args: object, **kwargs: object) -> object:
            raise openai.APIConnectionError(request=httpx.Request("POST", "http://openai"))

    agent = LangGraphChatAgent(GraphRuntime(Broken()), _client(_route))

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "LLM_PROVIDER_ERROR"


async def test_LLM이_아닌_실패는_INTERNAL이고_예외_원문이_안_나간다() -> None:
    """checkpoint DB 장애가 `LLM_PROVIDER_ERROR`로 나가면 server가 원인을 잘못 읽습니다.

    `message`는 계약이 "UI 표시 가능한 사유"로 정의합니다 — `the connection is closed`
    같은 영문이 그대로 사용자 화면에 뜨면 안 됩니다.
    """

    class Broken:
        def bind_tools(self, tools: object, *args: object, **kwargs: object) -> "Broken":
            return self

        async def ainvoke(self, *args: object, **kwargs: object) -> object:
            raise RuntimeError("the connection is closed")

    agent = LangGraphChatAgent(GraphRuntime(Broken()), _client(_route))

    events = [event async for event in agent.stream(_turn())]

    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "INTERNAL"
    assert "connection is closed" not in events[-1].message


# ── 프롬프트 링크 ─────────────────────────────────────────────────────────


class _StubPrompts:
    """정해진 결과만 돌려주는 프롬프트 소스입니다. Langfuse를 안 탑니다."""

    def __init__(self, langfuse_prompt: object | None) -> None:
        self._langfuse_prompt = langfuse_prompt

    def resolve(self, name: str, fallback: str) -> ResolvedPrompt:
        return ResolvedPrompt(fallback, self._langfuse_prompt)


class _Probe(BaseCallbackHandler):
    """`on_chain_start`의 metadata를 모읍니다 — langfuse가 링크를 등록하는 바로 그 자리입니다."""

    def __init__(self) -> None:
        self.metadatas: list[dict[str, Any]] = []

    def on_chain_start(
        self, serialized: Any, inputs: Any, *, metadata: Any = None, **kwargs: Any
    ) -> None:
        if metadata:
            self.metadatas.append(metadata)


async def test_langfuse_prompt가_있으면_노드가_template_metadata로_실어_보낸다() -> None:
    sentinel = object()
    probe = _Probe()
    agent = LangGraphChatAgent(
        GraphRuntime(
            _model("안녕하세요"),
            prompts=_StubPrompts(sentinel),
            callback_factory=lambda: [probe],
        ),
        _client(_route),
    )

    async for _ in agent.stream(_turn()):
        pass

    linked = [m for m in probe.metadatas if m.get("langfuse_prompt") is sentinel]
    assert linked, "노드가 langfuse_prompt를 metadata로 싣지 않았습니다"


# ── 도구 결과 요약에서 UUID 가리기 ─────────────────────────────────────────


def test_finished_summary는_UUID를_가린다() -> None:
    """`linear_list_teams`류가 돌려주는 `· id: <uuid>`가 SSE summary에 안 나가야 합니다.

    spec 성공 기준 "UUID를 사용자에게 노출하지 않는다"를 지키는 지점입니다 — codex 2회차가
    `graph.py:428-433`(현재 `_finished`)에서 `body[:200]`을 그대로 summary로 실어 UUID가
    새는 것을 지적했습니다.
    """
    message = ToolMessage(
        content="- App (APP) · id: d64901ac-1111-4a2b-8c3d-000000000001",
        tool_call_id="c1",
        name="linear_list_teams",
    )

    result = chat_events._finished(message)

    assert result.summary is not None
    assert "d64901ac-1111-4a2b-8c3d-000000000001" not in result.summary
    assert "App" in result.summary


def test_finished_summary는_라벨_없는_UUID도_가린다() -> None:
    """`· id:` 라벨을 안 붙인 새 도구가 와도 표준 UUID 형식이면 가려져야 합니다."""
    message = ToolMessage(
        content="team d64901ac-1111-4a2b-8c3d-000000000001 선택됨",
        tool_call_id="c1",
        name="linear_list_teams",
    )

    result = chat_events._finished(message)

    assert result.summary is not None
    assert "d64901ac-1111-4a2b-8c3d-000000000001" not in result.summary


def test_finished_url과_identifier는_안_지워진다() -> None:
    """이슈 생성 결과(`APP-1 이슈를 만들었습니다: http://…`)는 UUID 형식이 아니라 그대로 남아야 합니다.

    **`url`은 도구가 정합니다.** 본문에서 `http`로 시작하는 단어를 집던 방식은
    조회 결과에 섞인 남의 링크를 "만든 리소스"로 내보냈습니다.
    """
    content, artifact = success("APP-1 이슈를 만들었습니다: http://x/1", url="http://x/1")
    message = ToolMessage(
        content=content,
        tool_call_id="c1",
        name="linear_create_issue",
        artifact=artifact,
    )

    result = chat_events._finished(message)

    assert result.summary == "APP-1 이슈를 만들었습니다: http://x/1"
    assert result.url == "http://x/1"


# ── 승인 카드 요약 ────────────────────────────────────────────────────────


def test_update_issue_승인_카드가_바뀌는_필드를_보여준다() -> None:
    """`linear_update_issue`는 `title`도 `term`도 없어서 예전 `summarize`는
    `linear.update_issue`만 찍었습니다 — 사용자가 무엇을 승인하는지 몰랐습니다.

    **`summarize`의 출력은 `_redact_ids`를 안 거치고** `interrupt()` payload로 그대로
    승인 카드가 됩니다 — 그래서 UUID인 `issue_id`·`assignee_id` 대신 바뀌는 필드
    이름만 보여줘야 합니다.
    """
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={
            "issue_id": "d64901ac-1111-4a2b-8c3d-000000000001",
            "assignee_id": "d64901ac-1111-4a2b-8c3d-000000000002",
            "label_ids": ["L1", "L2"],
        },
    )

    summary = approval_gate.summarize(call)

    assert "담당자" in summary
    assert "라벨" in summary
    assert "우선순위" not in summary, "안 바뀌는 필드는 카드에 나오면 안 됩니다"
    assert not chat_events._UUID_PATTERN.search(summary), f"카드에 UUID가 남았습니다: {summary}"


def test_update_issue_승인_카드가_지우는_변경도_보여준다() -> None:
    """`priority=0`은 "우선순위를 지워라", `label_ids=[]`는 "라벨을 전부 지워라"입니다.
    진위 판정으로 고르면 지우는 승인이 카드에서 사라집니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "priority": 0, "label_ids": []},
    )

    summary = approval_gate.summarize(call)

    assert "우선순위" in summary
    assert "라벨" in summary


def test_update_issue_승인_카드가_우선순위_유지는_안_보여준다() -> None:
    """`priority=-1`은 "그대로 둠" sentinel입니다. 다른 필드(`label_ids`)가 바뀌어도
    우선순위 자체는 안 바뀌었으니 카드에 나오면 안 됩니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "priority": -1, "label_ids": ["L1"]},
    )

    summary = approval_gate.summarize(call)

    assert "우선순위" not in summary, "sentinel(-1)인데 변경 필드로 나왔습니다"
    assert "라벨" in summary


def test_update_issue_승인_카드가_담당자_지우기도_보여준다() -> None:
    """`assignee_id=""`은 담당자를 지우라는 요청입니다. 진위 판정을 쓰면 빈 문자열이
    거짓이라 카드에서 사라집니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "assignee_id": ""},
    )

    summary = approval_gate.summarize(call)

    assert "담당자" in summary


def test_update_issue_승인_카드가_마감일_지우기도_보여준다() -> None:
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "due_date": ""},
    )

    summary = approval_gate.summarize(call)

    assert "마감일" in summary


def test_update_issue_승인_카드가_프로젝트_지우기도_보여준다() -> None:
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "project_id": ""},
    )

    summary = approval_gate.summarize(call)

    assert "프로젝트" in summary


def test_update_issue_승인_카드가_담당자_마감일_프로젝트_유지는_안_보여준다() -> None:
    """안 넘긴 값(`None`)은 "그대로 둠"이라 카드에 나오면 안 됩니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={
            "issue_id": "x",
            "assignee_id": None,
            "due_date": None,
            "project_id": None,
            "label_ids": ["L1"],
        },
    )

    summary = approval_gate.summarize(call)

    assert "담당자" not in summary
    assert "마감일" not in summary
    assert "프로젝트" not in summary
    assert "라벨" in summary


def test_생성_카드는_여전히_제목을_보여준다() -> None:
    """수정 분기가 나머지 도구의 요약을 바꾸면 안 됩니다."""
    call = ToolCall(name="linear_create_issue", id="c1", args={"title": "배포 스크립트 수정"})

    assert approval_gate.summarize(call) == "linear.create_issue: 배포 스크립트 수정"


def test_create_issue_승인_카드가_담당자_우선순위도_보여준다() -> None:
    """생성도 담당자·우선순위·라벨·마감일·상태를 지정할 수 있는데, 예전 `summarize`는
    제목만 찍는 분기로 떨어져서 사용자가 못 본 담당자·우선순위를 승인했습니다.

    카드에는 제목도 그대로 남아야 하고(생성에서 가장 쓸모 있는 식별자), id 값은
    한 글자도 실리면 안 됩니다.
    """
    call = ToolCall(
        name="linear_create_issue",
        id="c1",
        args={
            "team_id": "d64901ac-1111-4a2b-8c3d-000000000001",
            "title": "배포 스크립트 수정",
            "assignee_id": "d64901ac-1111-4a2b-8c3d-000000000002",
            "priority": 2,
        },
    )

    summary = approval_gate.summarize(call)

    assert "배포 스크립트 수정" in summary
    assert "담당자" in summary
    assert "우선순위" in summary
    assert "라벨" not in summary, "안 지정한 필드는 카드에 나오면 안 됩니다"
    assert not chat_events._UUID_PATTERN.search(summary), f"카드에 id가 남았습니다: {summary}"


def test_create_issue_승인_카드가_우선순위_sentinel은_안_보여준다() -> None:
    """`-1`은 생성에서도 "지정 안 함" sentinel입니다. 진위 판정만 쓰면 `-1`이
    참이라 카드에 잘못 나옵니다."""
    call = ToolCall(
        name="linear_create_issue",
        id="c1",
        args={"title": "제목", "priority": -1},
    )

    assert "우선순위" not in approval_gate.summarize(call)


def test_카드가_문자열이_아닌_제목도_보여준다() -> None:
    """`summarize`는 **JSON schema 검증 전에** 돕니다. 모델이 `title`을 객체로 보내면
    문자열을 가정한 코드가 `TypeError`를 내고, 이 함수는 도구 경계 밖이라 승인 카드
    대신 턴이 `INTERNAL`로 죽었습니다."""
    call = ToolCall(name="linear_create_issue", id="c1", args={"title": {"text": "제목"}})

    summary = approval_gate.summarize(call)

    assert "제목" in summary, f"제목을 통째로 잃었습니다: {summary}"


@pytest.mark.parametrize("priority", ["2", 2.0])
def test_카드가_타입이_다른_우선순위도_보여준다(priority: object) -> None:
    """Pydantic이 `"2"`·`2.0`을 `2`로 바꿔서 Linear에는 우선순위 2가 나갑니다.
    카드가 파이썬 타입으로 판정하면(`isinstance(value, int)`) 그 변경을 안 보여준 채
    사용자가 승인하게 됩니다 — 카드와 실제로 나가는 요청이 어긋나면 안 됩니다."""
    call = ToolCall(
        name="linear_create_issue", id="c1", args={"title": "제목", "priority": priority}
    )

    assert "우선순위" in approval_gate.summarize(call)


HOSTILE_ARGS: tuple[object, ...] = (
    None,
    [],
    "문자열",
    {"title": {"text": "제목"}},
    {"title": ["가", "나"]},
    {"title": 12345},
    {"title": "제목", "priority": "2"},
    {"title": "제목", "priority": 2.0},
    {"priority": {"값": 1}},
    {"label_ids": {}},
    {"state_id": []},
    {"due_date": 20260803},
    {"title": "가" * 500},
    {"title": "여러\n줄\n제목"},
)
"""모델이 실제로 낼 수 있는 인자 모양들입니다. 검증이 아직 안 돌아서 무엇이든 옵니다."""


@pytest.mark.parametrize("name", ["linear_create_issue", "linear_update_issue", "github_x"])
@pytest.mark.parametrize("args", HOSTILE_ARGS)
def test_카드_요약은_어떤_인자에도_한_줄_문자열이다(name: str, args: object) -> None:
    """**성질로 겁니다.** 타입 하나씩 막으면 다음 회차에 다음 타입이 나옵니다
    (`title`이 3회차, `priority`가 5회차였습니다). 예외가 새면 승인 카드 대신 턴이
    죽으므로, 여기서 error로 끝나는 것 자체가 그 사고입니다.
    """
    call = ToolCall(name=name, id="c1", args=args)  # type: ignore[typeddict-item]

    summary = approval_gate.summarize(call)

    assert isinstance(summary, str) and "\n" not in summary and len(summary) < 200, (
        f"카드 한 줄이 아닙니다: {summary!r}"
    )


async def test_langfuse_prompt가_없으면_template를_끼우지_않는다() -> None:
    """비-Runnable fake·fallback 경로가 그대로 돌아야 합니다 — 링크가 없으면 direct ainvoke."""
    probe = _Probe()
    agent = LangGraphChatAgent(
        GraphRuntime(
            _model("안녕하세요"), prompts=_StubPrompts(None), callback_factory=lambda: [probe]
        ),
        _client(_route),
    )

    async for _ in agent.stream(_turn()):
        pass

    assert not any("langfuse_prompt" in m for m in probe.metadatas)


def test_상한을_넘으면_artifact도_같이_줄인다() -> None:
    """**`content`만 줄이면 checkpoint 상한이 동작하지 않습니다.**

    `ToolResult.text`에 원문이 남고 그것도 함께 저장됩니다.
    """
    long_text = "\n".join(["가" * 200] * 200)
    content, artifact = success(long_text)
    message = ToolMessage(content=content, tool_call_id="c1", name="notes_read", artifact=artifact)

    clamped = chat_events.clamped(message)
    restored = ToolResult.of(clamped.artifact)

    assert len(str(clamped.content)) < len(long_text)
    assert restored is not None
    assert restored.text == clamped.content, "artifact에 원문이 남았습니다"
