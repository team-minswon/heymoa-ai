"""채팅 케이스 하나를 제품 runner 로 돌려 턴별 결과를 만듭니다.

pytest 게이트·데이터셋 실행 스크립트·실험이 **같은 함수**로 답을 만듭니다. 조립이 두 벌이면
게이트와 실험이 다른 경로를 잽니다. 정책·모델·프롬프트·콜백은 부르는 쪽이 넘깁니다 — 게이트는
배포 프롬프트를, 실험은 카세트를 문 모델과 조건마다 덮어쓴 정책을 씁니다.

전사·노트는 전부 합성입니다. `heymoa-server`와 검색은 대역으로 세웁니다.
"""

import logging
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any, Self

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.context import register_configure_hook
from langgraph.checkpoint.memory import InMemorySaver

from benchmarks.chat.cases import EVAL_USER_ID, EVAL_WORKSPACE_ID, ChatCase
from benchmarks.chat.runtime.doubles import ServedRequest, context_transport, provider_transport
from benchmarks.chat.runtime.evidence import EvidenceCallback
from benchmarks.chat.runtime.metrics import METRIC_LOGGER, MetricRows
from benchmarks.chat.runtime.search import FakeSearch
from benchmarks.settings import ChatSettings
from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    TurnEvent,
    TurnFailed,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.domain.value_objects.note_state import NoteState
from heymoa.infrastructure.agent.chatbot.citation_marks import cited_answer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner, build_chat_runner
from heymoa.infrastructure.config import settings as service_settings
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["TurnRun", "run_case"]

_EVIDENCE: ContextVar[BaseCallbackHandler | None] = ContextVar("chat_case_evidence", default=None)
register_configure_hook(_EVIDENCE, inheritable=True)
"""케이스 하나가 도는 동안 그 안의 모든 실행에 근거 기록 콜백을 붙입니다. 제품 runner 는 콜백을 받지 않습니다."""

EVAL_TOKEN = "eval-token"  # noqa: S105 — 대역만 받는 가짜 토큰입니다
"""가짜 연동 토큰입니다. 케이스 JSON에는 토큰을 안 적습니다. 외부 HTTP는 대역이 막습니다."""

_SERVER_TOKEN = "eval"  # noqa: S105 — 대역만 받는 가짜 서버 토큰입니다


@dataclass(frozen=True, slots=True)
class TurnRun:
    """한 턴의 실제 결과입니다. 평가가 이걸 봅니다."""

    answer: str
    """사용자에게 흘린 답입니다. 인용 표식을 걷어낸 본문입니다."""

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

    requests: list[ServedRequest] = field(default_factory=list)
    """이 턴에 서버·provider 대역이 받은 요청을 받은 순서대로 담습니다. 규칙 층이 읽습니다."""

    cited_answer: str = ""
    """checkpoint 에 남은 표식 있는 전문입니다. 주장 판정이 인용을 볼 때 이것을 읽습니다."""

    screen: list[tuple[int, str, str]] = field(default_factory=list)
    """사용자 화면에 선 순서대로 (턴 시작부터 ms, 종류, 문구)입니다. 종류는 진행·단계·답입니다.

    답은 첫 조각이 선 때 하나만 남깁니다. 기다리는 동안 화면이 비는 구간을 재려는 것입니다(APP-848). 녹음 재생은
    시각이 실제와 달라 이 칸을 판정에 쓰지 않습니다.
    """


async def run_case(
    case: ChatCase,
    *,
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    settings: ChatSettings,
    search: TranscriptReader | None = None,
    proposals: ProposalReader | None = None,
    web: WebSearch | None = None,
) -> list[TurnRun]:
    """케이스 하나를 멀티턴으로 돌리고 턴별 결과를 돌려줍니다.

    Args:
        settings: 승인을 이어 주는 상한과 대역의 조정 값입니다. 벤치마크 설정 yml 의 `chat` 입니다.
        search: 전사 검색입니다. 비면 케이스 전사에서 낱말 겹침으로 찾는 대역(`FakeSearch`)입니다.
        proposals: 명제 검색입니다. 실물 색인이면 운영과 같은 것이고, 비면 `proposals_search` 가 쓸 수 없다고 답합니다.
        web: 웹 검색입니다. 비면 `web_search` 가 쓸 수 없다고 답합니다.
    """
    # 클라이언트 생성부터 턴 실행까지 같은 try/finally에 두어 어느 단계가 실패해도 연결을 닫습니다.
    # 모델에게 흘러간 근거를 첫 등장 순서대로 모읍니다. 사전의 키로 두어 중복을 거릅니다.
    captured: dict[str, None] = {}
    # 두 대역이 받은 요청을 한 줄로 모읍니다. 턴마다 그 턴에 더해진 만큼만 잘라 싣습니다.
    requests: list[ServedRequest] = []
    # 표식 있는 전문은 checkpoint 에만 남습니다. 턴마다 거기서 꺼냅니다.
    saver = InMemorySaver()
    client = httpx.AsyncClient(
        transport=context_transport(
            case, requests, line_interval_ms=settings.note_line_interval_ms
        ),
        base_url="http://server",
    )
    runner = build_chat_runner(
        policies,
        models,
        prompts,
        server=client,
        token=_SERVER_TOKEN,
        search=FakeSearch.from_case(
            case,
            min_term_chars=settings.search_min_term_chars,
            line_interval_ms=settings.note_line_interval_ms,
        )
        if search is None
        else search,
        proposals=proposals,
        provider=provider_transport(case, requests),
        external_writes=service_settings.ChatSettings().external_writes_enabled,
        checkpointer=saver,
        web=web,
    )
    token = _EVIDENCE.set(EvidenceCallback(_capture_into(captured)))
    try:
        with _collect_metric_rows() as rows:
            return [
                await _run_turn(
                    runner, saver, case, turn.user, captured, rows, settings.max_approvals, requests
                )
                for turn in case.turns
            ]
    finally:
        _EVIDENCE.reset(token)
        await client.aclose()


def _capture_into(captured: dict[str, None]) -> Callable[[str], None]:
    """빈 조각은 버리고, 처음 본 조각만 순서대로 남깁니다."""

    def capture(text: str) -> None:
        if text:
            captured.setdefault(text, None)

    return capture


@contextmanager
def _collect_metric_rows() -> Iterator[MetricRows]:
    """런타임 지표 줄을 받는 동안 지표 로거를 INFO 로 열고, 나갈 때 핸들러와 레벨을 되돌립니다."""
    rows = MetricRows()
    logger = logging.getLogger(METRIC_LOGGER)
    previous_level = logger.level
    logger.addHandler(rows)
    logger.setLevel(logging.INFO)
    try:
        yield rows
    finally:
        logger.removeHandler(rows)
        logger.setLevel(previous_level)


async def _run_turn(
    runner: LangGraphAgentRunner,
    saver: InMemorySaver,
    case: ChatCase,
    message: str,
    captured: dict[str, None],
    rows: MetricRows,
    max_approvals: int,
    requests: list[ServedRequest],
) -> TurnRun:
    served_before = len(requests)
    credentials = ToolCredentialsDto(dict.fromkeys(case.integrations, EVAL_TOKEN))
    turn = _case_turn(case, message)
    started = time.perf_counter()
    async with runner.session(turn, credentials) as session:
        timed = await _stream(session, case, max_approvals)
    events = [event for _, event in timed]
    # 컨텍스트는 매 턴 다시 읽히고 이전 턴 도구 결과는 히스토리로 남습니다. 그래서 턴 i의
    # 근거는 턴 i까지 누적된 캡처입니다. 그 시점 스냅숏을 넣습니다 (이후 턴 캡처가 안 섞이게).
    run = _to_turn_run(events, list(captured), rows.last(), requests[served_before:])
    cited = await _cited_answer(saver, turn.chat_id)
    return replace(run, cited_answer=cited, screen=_screen(timed, started))


async def _cited_answer(saver: InMemorySaver, chat_id: str) -> str:
    """이 턴 오케스트레이터 답의 표식 있는 전문입니다. checkpoint 가 없으면 빈 문자열입니다."""
    saved = await saver.aget_tuple({"configurable": {"thread_id": chat_id}})
    if saved is None:
        return ""
    return cited_answer(saved.checkpoint["channel_values"].get("messages", []))


def _case_turn(case: ChatCase, message: str) -> ChatTurn:
    """케이스가 말하는 대화 하나입니다.

    `profile`·`kind` 필드는 **이름을 그대로 둡니다** — 이미 쌓인 케이스 JSON 이 그 키를 들고
    있습니다. `profile`이 `note`인 케이스는 **범위에 회의록을 붙인 턴**으로 읽습니다.
    """
    return ChatTurn(
        chat_id=f"eval-{case.name}",
        message=message,
        workspace_id=EVAL_WORKSPACE_ID,
        note_ids=case.scoped_note_ids(),
        project_ids=case.project_ids,
        requested_by_user_id=EVAL_USER_ID,
        note_states=_note_states(case),
    )


_STATES = {"meeting": ("IN_PROGRESS", "DIARIZING"), "review": ("ENDED", "REVIEWABLE")}
"""실험 조건의 노트 상태를 server 가 보낼 값으로 옮깁니다. 회의 중은 분석 전이고, 검토 가능은 회의가 끝났습니다."""


def _note_states(case: ChatCase) -> tuple[NoteState, ...]:
    if case.note_state is None:
        return ()
    meeting, flow = _STATES[case.note_state]
    return tuple(NoteState(note_id, meeting, flow) for note_id in case.scoped_note_ids())


async def _stream(
    session: AgentSession, case: ChatCase, max_approvals: int
) -> list[tuple[float, TurnEvent]]:
    """승인으로 멈추면 케이스가 허용한 만큼 이어 받습니다.

    이어 주지 않으면 승인 대기에서 턴이 끝나서, 도구를 부르겠다고 말한 것이 부른 것으로 보입니다.
    """
    events: list[tuple[float, TurnEvent]] = []
    resume: ApprovalDecision | None = None
    for _ in range(max_approvals + 1):
        chunk = [(time.perf_counter(), event) async for event in session.stream(resume)]
        events += chunk
        requested = any(isinstance(event, ApprovalRequested) for _, event in chunk)
        resume = _approval_resume(case, requested)
        if resume is None:
            return events
    return events


def _screen(timed: Sequence[tuple[float, TurnEvent]], started: float) -> list[tuple[int, str, str]]:
    """화면에 선 줄을 순서대로 남깁니다. 답은 첫 조각이 선 때 하나입니다."""
    lines: list[tuple[int, str, str]] = []
    answered = False
    for at, event in timed:
        ms = round((at - started) * 1000)
        if isinstance(event, ThinkingDelta):
            lines.append((ms, "진행", event.text))
        elif isinstance(event, ToolStarted):
            lines.append((ms, "단계", event.summary or event.tool))
        elif isinstance(event, TextDelta) and event.delta.strip() and not answered:
            answered = True
            lines.append((ms, "답", event.delta))
    return lines


def _approval_resume(case: ChatCase, requested: bool) -> ApprovalDecision | None:
    """승인 요청이 왔을 때 무엇으로 이어 줄 것인가. 케이스가 답을 적어야 이어 줍니다."""
    return case.approval_decision if requested else None


def _to_turn_run(
    events: Sequence[TurnEvent],
    contexts: list[str],
    metrics: dict[str, str] | None,
    requests: list[ServedRequest],
) -> TurnRun:
    """한 턴의 사건 흐름을 평가가 보는 결과로 접습니다."""
    texts = [(at, event.delta) for at, event in enumerate(events) if isinstance(event, TextDelta)]
    trace = _ToolTrace.from_events(events)
    return TurnRun(
        answer="".join(delta for _, delta in texts),
        tools=trace.names,
        results=trace.results,
        failed=_failure_of(events),
        contexts=contexts,
        tool_args=trace.args,
        first_text_at=next((at for at, delta in texts if delta.strip()), None),
        tool_starts=trace.starts,
        approval_pending=trace.pending,
        metrics=metrics,
        requests=requests,
    )


@dataclass(frozen=True, slots=True)
class _ToolTrace:
    """한 턴의 도구 사건을 모은 것입니다."""

    names: list[str]
    args: dict[str, list[dict[str, Any]]]
    starts: dict[str, int]
    results: list[tuple[str, str, str]]
    pending: str | None
    """승인 요청이 왔는데 끝나지 않은 도구입니다."""

    @classmethod
    def from_events(cls, events: Sequence[TurnEvent]) -> Self:
        names: list[str] = []
        args: dict[str, list[dict[str, Any]]] = {}
        starts: dict[str, int] = {}
        results: list[tuple[str, str, str]] = []
        called: dict[str, str] = {}  # 도구 호출 id → 이름. 끝난 사건에는 이름이 안 실립니다
        pending: dict[str, str] = {}  # 승인 요청이 온 도구 → 아직 안 끝난 것만 남습니다
        for at, event in enumerate(events):
            if isinstance(event, ToolStarted):
                name = _recorded_name(event)
                names.append(name)
                called[event.tool_call_id] = name
                args.setdefault(name, []).append(dict(event.args or {}))
                starts.setdefault(name, at)
            elif isinstance(event, ToolFinished):
                name = called.get(event.tool_call_id, "?")
                results.append((name, event.status, event.summary or ""))
                pending.pop(event.tool_call_id, None)
            elif isinstance(event, ApprovalRequested):
                pending[event.request.tool_call_id] = event.request.tool
        return cls(names, args, starts, results, next(iter(pending.values()), None))


_DATASET_NAMES = {
    "meeting.summary": "notes.read",
    "workspace.project_knowledge": "project.knowledge_list",
    "workspace.project_item": "project.knowledge_detail",
}
"""지금 도구 이름 → 데이터셋 기대 파일이 쓰는 옛 이름입니다. 기대 파일은 고치지 않고 기록할 때 맞춥니다.

회의 하나를 읽던 `notes.read` 가 회의 분석(`meeting.summary`)과 회의 안 전사 검색으로 갈렸습니다.
"""


def _recorded_name(event: ToolStarted) -> str:
    """기록할 도구 이름입니다. 데이터셋 기대값(`tools`·`forbid`·`tool_args`)이 쓰는 이름으로 맞춥니다.

    - 새 승인 지식 목록·상세는 각각 기존 기대 이름에 대응합니다. 구형 trace의 합친 읽기만
      `item` 유무로 가릅니다. 새 다중 홉은 구형 한 걸음 조회와 동등하지 않아 이름을 유지합니다.
    - 전사 검색을 `notes` 로 회의 안에 좁혀 부른 것은 옛 `notes.read(query)` 입니다. 범위 회의에서
      「워크스페이스 검색은 하지 말라」(`forbid: transcripts.search`)는 기대가 그 호출을 막지 않게 합니다.
    """
    args = event.args or {}
    if event.tool == "project.knowledge_read":
        return "project.knowledge_detail" if args.get("item") else "project.knowledge_list"
    if event.tool == "transcripts.search" and args.get("notes"):
        return "notes.read"
    return _DATASET_NAMES.get(event.tool, event.tool)


def _failure_of(events: Sequence[TurnEvent]) -> str | None:
    """마지막 실패의 이유입니다. 이름만 남기면 어느 실패인지 알 수가 없어 원인을 그대로 싣습니다."""
    failure = next((event for event in reversed(events) if isinstance(event, TurnFailed)), None)
    if failure is None:
        return None
    return f"{type(failure.cause).__name__}: {failure.cause}"
