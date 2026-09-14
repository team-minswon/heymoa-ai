"""채팅 케이스 하나를 제품 runner 로 돌려 턴별 결과를 만듭니다.

pytest 게이트·데이터셋 실행 스크립트·실험이 **같은 함수**로 답을 만듭니다. 조립이 두 벌이면
게이트와 실험이 다른 경로를 잽니다. 정책·모델·프롬프트·콜백은 부르는 쪽이 넘깁니다 — 게이트는
배포 프롬프트를, 실험은 카세트를 문 모델과 조건마다 덮어쓴 정책을 씁니다.

전사·노트는 전부 합성입니다. `heymoa-server`와 검색은 대역으로 세웁니다.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from benchmarks.chat.case import ChatCase
from benchmarks.chat.doubles import FakeSearch, context_transport, provider_transport
from benchmarks.chat.evidence import EvidenceCallback
from benchmarks.chat.metrics import METRIC_LOGGER, MetricRows
from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnEvent,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["CallbackFactory", "TurnRun", "run_case"]

CallbackFactory = Callable[[], list[BaseCallbackHandler]]
"""턴마다 붙일 관측 콜백을 만듭니다. 근거 기록 콜백은 여기서 따로 붙입니다."""

EVAL_TOKEN = "eval-token"  # noqa: S105 — 대역만 받는 가짜 토큰입니다
"""가짜 연동 토큰입니다. 케이스 JSON에는 토큰을 안 적습니다. 외부 HTTP는 대역이 막습니다."""

MAX_APPROVALS = 4
"""한 턴에서 승인을 이만큼까지 이어 줍니다. 없으면 승인 루프가 안 끝날 수 있습니다."""

EVAL_NOTE_ID = "0NOTEA0000001"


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


async def run_case(
    case: ChatCase,
    *,
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    callbacks: CallbackFactory,
) -> list[TurnRun]:
    """케이스 하나를 멀티턴으로 돌리고 턴별 결과를 돌려줍니다."""
    # 실행 중에 모델에게 흘러간 근거를 여기 누적합니다. 중복은 첫 등장만 남기고 순서를 지킵니다.
    captured: list[str] = []
    seen: set[str] = set()

    def capture(text: str) -> None:
        if text and text not in seen:
            seen.add(text)
            captured.append(text)

    client = httpx.AsyncClient(transport=context_transport(case), base_url="http://server")
    runner = LangGraphAgentRunner(
        policies.chat,
        models,
        prompts,
        default_catalog(policies.chat.limits.rendering),
        ToolDeps(
            search=FakeSearch(case.search_hits),
            external=Transport(policies.tools.http_timeout_seconds, provider_transport(case)),
        ),
        TurnScopedContexts(HttpContextSource(client, "eval")),
        InMemorySaver(),
        lambda: [*callbacks(), EvidenceCallback(capture)],
    )
    rows = MetricRows()
    logger = logging.getLogger(METRIC_LOGGER)
    logger.addHandler(rows)
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        return [await _run_turn(runner, case, turn.user, captured, rows) for turn in case.turns]
    finally:
        logger.removeHandler(rows)
        logger.setLevel(previous_level)
        await client.aclose()


def _case_turn(case: ChatCase, message: str) -> ChatTurn:
    """케이스가 말하는 대화 하나입니다.

    `profile`·`kind` 필드는 **이름을 그대로 둡니다** — 이미 올라간 Langfuse 데이터셋 아이템이
    그 키로 붙어 있습니다. `profile`이 `note`인 케이스는 **범위에 회의록을 붙인 턴**으로 읽습니다.
    """
    return ChatTurn(
        chat_id=f"eval-{case.name}",
        message=message,
        workspace_id="0WSEVAL000001",
        note_ids=case.note_ids or ((EVAL_NOTE_ID,) if case.profile == "note" else ()),
    )


def _approval_resume(case: ChatCase, requested: bool) -> ApprovalDecision | None:
    """승인 요청이 왔을 때 이어 줄 것인가. 케이스가 허용해야 이어 줍니다."""
    if not requested or not case.approves:
        return None
    return ApprovalDecision.APPROVED


async def _stream(session: AgentSession, case: ChatCase) -> list[TurnEvent]:
    """승인으로 멈추면 케이스가 허용한 만큼 이어 받습니다.

    이어 주지 않으면 승인 대기에서 턴이 끝나서, 도구를 부르겠다고 말한 것이 부른 것으로 보입니다.
    """
    events: list[TurnEvent] = []
    resume: ApprovalDecision | None = None
    for _ in range(MAX_APPROVALS + 1):
        chunk = [event async for event in session.stream(resume)]
        events += chunk
        requested = any(isinstance(event, ApprovalRequested) for event in chunk)
        resume = _approval_resume(case, requested)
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
    chat_turn = _case_turn(case, message)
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
