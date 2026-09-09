"""챗봇 케이스 하나를 실제 모델로 돌려 턴별 결과를 만듭니다.

pytest fixture(`tests/evaluation/conftest.py`)와 데이터셋 실행 스크립트
(`scripts/run_chatbot_eval.py`)가 **같은 함수**로 답을 만듭니다. 두 곳이 답을 따로
만들면 게이트와 스코어가 서로 다른 것을 재게 됩니다.

전사·노트는 전부 합성입니다. `heymoa-server`와 검색은 대역으로 세웁니다.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnEvent,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.application.interfaces.transcript_search import (
    RetrievedHit,
    TranscriptIndex,
    TranscriptSearch,
)
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.prompts import LangfusePrompts, PromptSource, StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from tests.evaluation.chatbot.evidence import evidence
from tests.evaluation.chatbot.loading import EVAL_NOTE_ID, ChatCase
from tests.evaluation.chatbot.metrics import METRIC_LOGGER, MetricRows
from tests.factories.policies import RENDERING
from tests.factories.policies import transport as external_transport

__all__ = [
    "TurnRun",
    "UnexpectedRequestError",
    "approval_resume",
    "build_models",
    "case_turn",
    "build_prompts",
    "provider_transport",
    "run_case",
]

Capture = Callable[[str], None]
"""모델에게 흘러간 근거 한 조각을 기록합니다. 중복 제거·순서 유지는 호출부가 맡습니다."""


@dataclass(frozen=True, slots=True)
class TurnRun:
    """한 턴의 실제 결과입니다. 평가가 이걸 봅니다."""

    answer: str
    tools: list[str]
    results: list[tuple[str, str, str]]
    """(도구 이름, status, summary) — 검색이 진짜 hit를 냈는지 봅니다."""

    failed: str | None
    contexts: list[str]
    """이 턴까지 모델에게 실제로 흘러간 근거의 누적 스냅숏입니다. 채점은 이것만 봅니다 —
    골든 케이스에서 재구성하지 않아서 주입 배선이 바뀌어도 코퍼스가 조용히 안 어긋납니다.
    """

    tool_args: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    """계약 이름 → 그 턴에 모델이 넘긴 인자들. **턴마다 새로 만듭니다** — 누적하면
    2턴이 1턴의 인자를 물려받아 도구를 안 불러도 통과합니다.
    """

    first_text_at: int | None = None
    """첫 텍스트가 몇 번째 사건이었나. 프리앰블이 도구보다 먼저 나갔는지를 봅니다."""

    tool_starts: dict[str, int] = field(default_factory=dict)
    """계약 이름 → 그 도구가 처음 시작된 사건 번호."""

    approval_pending: str | None = None
    """승인 대기로 끝난 도구입니다. 남아 있으면 그 턴은 도구를 실제로는 안 돌았습니다."""

    metrics: dict[str, str] | None = None
    """런타임이 낸 지표 한 줄입니다. 줄이 안 왔으면 해당 없음입니다."""


def build_models(settings: Settings) -> ModelRegistry:
    gateway = load_policies().gateway
    return ModelRegistry(
        settings.llm.api_key.get_secret_value(),
        settings.llm.base_url,
        timeout_seconds=gateway.request_timeout_seconds,
        providers=gateway.allowed_providers,
    )


def build_prompts(settings: Settings) -> PromptSource:
    """**Langfuse를 켜면 평가가 production 프롬프트를 검증합니다.**"""
    policies = load_policies()
    fallbacks = policies.prompt_fallbacks
    if settings.observability.tracing_enabled:
        return LangfusePrompts(fallbacks, policies.prompt_fetch)
    return StaticPrompts(fallbacks)


def context_transport(case: ChatCase) -> httpx.MockTransport:
    """heymoa-server 대역. 노트 컨텍스트와 워크스페이스 목록을 케이스대로 돌려줍니다.

    **여기서 근거를 기록하지 않습니다.** 모델이 실제로 받은 것은 `EvidenceCallback`이 잡습니다 —
    이 자리에서 잡으려면 도구·컨텍스트 조립이 하는 변환(목록 포맷·전사 자르기)을 손으로
    재현해야 하고, 변환이 하나 늘 때마다 어긋납니다 (APP-179).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "/workspaces/" in request.url.path:
            return httpx.Response(
                200,
                json={"success": True, "data": {"notes": _workspace_notes(case)}, "error": None},
            )
        # `/notes/{id}/context` — path의 note_id를 봅니다. workspace에서 모델이 검색 결과의
        # 노트를 `notes.read`로 확인할 때, 요청한 노트를 돌려줘야 실제 서비스와 같습니다.
        note_id = request.url.path.rstrip("/").split("/")[-2]
        note = case.note_bodies.get(note_id, case.note or {})
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": note_id,
                    "title": note.get("title", ""),
                    "meetingStatus": note.get("meetingStatus", "ENDED"),
                    "transcript": [
                        {"text": line, "startMs": i * 30000}
                        for i, line in enumerate(note.get("transcript", []))
                    ],
                    "analysis": note.get("analysis"),
                },
                "error": None,
            },
        )

    return httpx.MockTransport(handler)


EVAL_TOKEN = "eval-token"  # noqa: S105 — 대역만 받는 가짜 토큰입니다
"""가짜 연동 토큰입니다. 케이스 JSON에는 토큰을 안 적습니다.

외부 HTTP는 대역이 막아서 진짜 API로 안 나갑니다.
"""

MAX_APPROVALS = 4
"""한 턴에서 승인을 이만큼까지 이어 줍니다. 없으면 승인 루프가 안 끝날 수 있습니다."""


class UnexpectedRequestError(AssertionError):
    """대역이 모르는 provider 요청입니다.

    조용한 기본 응답을 주면 "빈 결과 성공"과 진짜 실패가 안 갈립니다.
    """


def provider_transport(case: ChatCase) -> httpx.MockTransport:
    """Linear·GitHub 대역. 케이스가 적은 응답만 줍니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        target = f"{request.method} {request.url} {request.content.decode('utf-8', 'replace')}"
        for stub in case.external:
            # 조각을 하나도 안 적은 stub은 아무것에도 안 맞습니다. 맞다고 보면 그것이
            # 모든 요청을 삼켜서, 모르는 요청을 거르는 장치가 케이스 하나로 꺼집니다.
            if stub.match and all(word in target for word in stub.match):
                return httpx.Response(stub.status, json=stub.body)
        raise UnexpectedRequestError(f"대역이 모르는 요청입니다: {target[:300]}")

    return httpx.MockTransport(handler)


def _workspace_notes(case: ChatCase) -> list[dict[str, Any]]:
    """붙인 회의록은 워크스페이스 목록에도 있어야 합니다. 실제 서비스는 늘 그렇습니다.

    목록에 없으면 리트리버와 `notes.read` 가 경계 밖으로 보고 걸러서, 모델이 손에 있는
    전사를 두고 "회의록이 없다" 고 답합니다 — 모델이 아니라 하네스의 결함이었습니다.
    """
    listed = list(case.workspace_notes)
    if (
        case.profile == "note"
        and case.note
        and not any(each.get("noteId") == EVAL_NOTE_ID for each in listed)
    ):
        listed.append(
            {
                "noteId": EVAL_NOTE_ID,
                "title": case.note.get("title", ""),
                "meetingStatus": case.note.get("meetingStatus", "ENDED"),
                "createdAt": "2026-08-01T00:00:00Z",
                "hasAnalysis": case.note.get("analysis") is not None,
            }
        )
    return listed


def case_turn(case: ChatCase, message: str) -> ChatTurn:
    """케이스가 말하는 대화 하나입니다.

    `profile`·`kind` 필드는 **이름을 그대로 둡니다** — 이미 올라간 Langfuse 데이터셋 아이템이
    그 키로 붙어 있습니다. 다만 뜻이 바뀌었습니다: 역할은 하나뿐이고, `profile`이 `note`인
    케이스는 **범위에 회의록을 붙인 턴**으로 읽습니다. `kind`는 이제 안 봅니다.
    """
    return ChatTurn(
        chat_id=f"eval-{case.name}",
        message=message,
        workspace_id="0WSEVAL000001",
        note_ids=case.note_ids or ((EVAL_NOTE_ID,) if case.profile == "note" else ()),
    )


def approval_resume(case: ChatCase, requested: bool) -> ApprovalDecision | None:
    """승인 요청이 왔을 때 이어 줄 것인가. 케이스가 허용해야 이어 줍니다."""
    if not requested or not case.approves:
        return None
    return ApprovalDecision.APPROVED


class FakeSearch(TranscriptIndex, TranscriptSearch):
    """검색 결과를 케이스가 준 대로 돌려줍니다.

    **실제 pgvector가 아닙니다.** 평가가 보는 건 임베딩 검색의 정확도가 아니라 모델의
    행동입니다 — 본문 질문에 `transcripts.search`를 고르는가, 결과에 근거해 답하는가.
    그래서 DB 없이 미리 심은 hit를 돌려줘서 모델이 진짜 결과를 받은 것처럼 굴게 합니다.

    **검색어가 hit 본문과 단어를 공유할 때만 답합니다.** 항상 주면 모델이 `query="회의"`처럼
    핵심어 없는 값으로 불러도 hit가 나와서, 무엇을 검색했는지가 검증되지 않습니다.
    """

    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        return False

    def __init__(self, hits: list[dict[str, Any]]) -> None:
        # **`RetrievedHit` 으로 감쌉니다.** 실물 lane 이 그것을 내고 RRF 가 `channels` 를
        # 읽습니다 — 맨 `SearchHit` 을 주면 도구가 AttributeError 로 터집니다.
        self._hits = [
            RetrievedHit(
                SearchHit(
                    note_id=str(h["noteId"]), text=str(h["text"]), start_ms=int(h["startMs"])
                ),
                frozenset({RetrievalChannel.VECTOR}),
            )
            for h in hits
        ]
        self._joined = " ".join(str(h["text"]) for h in hits)

    async def reindex(self, note_id: str, chunks: Sequence[Any]) -> None:
        """평가는 색인을 안 합니다. hit를 미리 들고 시작합니다."""

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        # **부분 문자열로 봅니다.** 정확 토큰 비교는 조사에서 깨집니다 — 검색어 "리팩터링"이
        # 본문 "리팩터링은"과 안 맞아 올바른 검색을 틀렸다고 봅니다.
        if not any(len(w) >= 2 and w in self._joined for w in query.split()):
            return []
        ids = set(scope.note_ids)
        # 실제 구현처럼 limit을 지킵니다 — 안 지키면 모델이 limit=0으로 잘못 불러도
        # 평가만 hit를 줘서 실제 경로와 갈라집니다.
        return [found for found in self._hits if found.hit.note_id in ids][:limit]


class EvidenceCallback(BaseCallbackHandler):
    """**모델이 실제로 받은 메시지**를 근거로 기록합니다.

    모델을 감싸지 않고 콜백으로 붙습니다. 감싸면 Langfuse 프롬프트 링크가 끊깁니다.

    도구 결과든 주입된 컨텍스트든 모델에게 가려면 이 훅을 지나므로, 중간 변환이 몇 개든
    근거가 자동으로 따라갑니다 (APP-179).
    """

    def __init__(self, capture: Capture) -> None:
        super().__init__()
        self._capture = capture

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[Any]], **kwargs: Any
    ) -> None:
        for batch in messages:
            for text in evidence(batch):
                self._capture(text)


async def run_case(case: ChatCase, settings: Settings) -> list[TurnRun]:
    """케이스 하나를 멀티턴으로 돌리고 턴별 결과를 돌려줍니다.

    **운영 채팅과 같은 설정으로 답을 만듭니다** (APP-236). 모델과 추론 강도는 `profiles.yml`이
    정하므로, 정책을 그대로 읽는 것이 곧 운영과 같게 재는 것입니다.
    """
    # 실행 중에 모델에게 흘러간 근거를 여기 누적합니다. 중복은 첫 등장만 남기고 순서를 지킵니다.
    captured: list[str] = []
    seen: set[str] = set()

    def capture(text: str) -> None:
        if text and text not in seen:
            seen.add(text)
            captured.append(text)

    callback_factory = observability.build_callback_factory(settings.observability)
    client = httpx.AsyncClient(transport=context_transport(case), base_url="http://server")
    runner = LangGraphAgentRunner(
        load_policies().chat,
        build_models(settings),
        build_prompts(settings),
        default_catalog(RENDERING),
        ToolDeps(
            knowledge=HttpProjectKnowledge(client, "eval"),
            graph=GraphRetriever(
                HttpKnowledgeGraph(client, "eval"), load_policies().knowledge_graph
            ),
            search=FakeSearch(case.search_hits),
            external=external_transport(provider_transport(case)),
        ),
        TurnScopedContexts(HttpContextSource(client, "eval")),
        InMemorySaver(),
        lambda: [*callback_factory(), EvidenceCallback(capture)],
    )
    rows = MetricRows()
    logger = logging.getLogger(METRIC_LOGGER)
    logger.addHandler(rows)
    logger.setLevel(logging.INFO)
    try:
        return [await _run_turn(runner, case, turn.user, captured, rows) for turn in case.turns]
    finally:
        logger.removeHandler(rows)
        await client.aclose()


async def _stream(session: AgentSession, case: ChatCase) -> list[TurnEvent]:
    """승인으로 멈추면 케이스가 허용한 만큼 이어 받습니다.

    이어 주지 않으면 승인 대기에서 턴이 끝나서, 도구를 부르겠다고 말한 것이 부른
    것으로 보입니다.
    """
    events: list[TurnEvent] = []
    resume: ApprovalDecision | None = None
    for _ in range(MAX_APPROVALS + 1):
        chunk = [event async for event in session.stream(resume)]
        events += chunk
        requested = any(isinstance(event, ApprovalRequested) for event in chunk)
        resume = approval_resume(case, requested)
        if resume is None:
            return events
    return events


async def _run_turn(
    runner: LangGraphAgentRunner,
    case: ChatCase,
    message: str,
    captured: list[str],
    rows: MetricRows,
) -> TurnRun:
    chat_turn = case_turn(case, message)
    credentials = ToolCredentials(dict.fromkeys(case.integrations, EVAL_TOKEN))
    async with runner.session(chat_turn, credentials) as session:
        events = await _stream(session, case)

    answer: list[str] = []
    tools: list[str] = []
    results: list[tuple[str, str, str]] = []
    tool_args: dict[str, list[dict[str, Any]]] = {}
    names: dict[str, str] = {}  # 도구 호출 id → 이름. 끝난 이벤트에는 이름이 안 실립니다
    failed: str | None = None
    first_text_at: int | None = None
    tool_starts: dict[str, int] = {}
    pending: dict[str, str] = {}  # 승인 요청이 온 도구 → 아직 안 끝난 것만 남습니다
    for index, event in enumerate(events):
        if isinstance(event, TextDelta):
            answer.append(event.delta)
            if first_text_at is None and event.delta.strip():
                first_text_at = index
        elif isinstance(event, ToolStarted):
            tools.append(event.tool)
            names[event.tool_call_id] = event.tool
            tool_args.setdefault(event.tool, []).append(dict(event.args or {}))
            tool_starts.setdefault(event.tool, index)
        elif isinstance(event, ToolFinished):
            name = names.get(event.tool_call_id, "?")
            results.append((name, event.status, event.summary or ""))
            pending.pop(event.tool_call_id, None)
        elif isinstance(event, ApprovalRequested):
            pending[event.request.tool_call_id] = event.request.tool
        elif type(event).__name__ == "TurnFailed":
            # 실패한 이유를 그대로 싣습니다. 이름만 남기면 어느 실패인지 알 수가 없습니다.
            cause = getattr(event, "cause", None)
            failed = f"{type(cause).__name__}: {cause}" if cause else type(event).__name__
    # 컨텍스트는 매 턴 다시 읽히고 이전 턴 도구 결과는 히스토리로 남습니다. 그래서 턴 i의
    # 근거는 턴 i까지 누적된 캡처입니다. 그 시점 스냅숏을 넣습니다 (이후 턴 캡처가 안 섞이게).
    return TurnRun(
        "".join(answer),
        tools,
        results,
        failed,
        list(captured),
        tool_args,
        first_text_at,
        tool_starts,
        next(iter(pending.values()), None),
        rows.last(),
    )
