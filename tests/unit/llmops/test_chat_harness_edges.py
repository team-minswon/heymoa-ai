"""하네스의 경계와 실패 경로. 모델을 안 부르고 이음매만 봅니다.

`test_chat_harness.py`가 정상 경로를 보고, 여기는 **어긋났을 때 무엇이 빨개지는가**를 봅니다.
승인이 안 끝나는 턴, 겹치는 대역, 공백만 있는 델타, 같은 도구를 두 번 부른 턴입니다.
"""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any, cast

import pytest

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    TurnEvent,
    TurnFinished,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest
from heymoa.infrastructure.agent.runner import LangGraphAgentRunner
from heymoa.infrastructure.external import github
from heymoa.infrastructure.external.http import EXPIRED, FailureError, Transport
from heymoa.infrastructure.external.linear import issues, options
from tests.evaluation.chatbot.harness import (
    EVAL_TOKEN,
    MAX_APPROVALS,
    TurnRun,
    _run_turn,
    _stream,
    provider_transport,
)
from tests.evaluation.chatbot.loading import CHAT_CASES, CHAT_IDS, ChatCase, Turn, build_case
from tests.evaluation.chatbot.metrics import MetricRows
from tests.evaluation.chatbot.rules import rule_reasoning_budget, rule_tools_finished
from tests.evaluation.execution import Once

LINEAR = "https://api.linear.app/graphql"


def _case(**extra: Any) -> ChatCase:
    raw: dict[str, Any] = {
        "name": "합성 케이스",
        "why": "하네스 검증",
        "profile": "workspace",
        "turns": [{"user": "무엇이 정해졌나요?", "expect": {}}],
    }
    return build_case(raw | extra)


def _case_file(stem: str) -> ChatCase:
    """레포에 실재하는 케이스 하나입니다."""
    return CHAT_CASES[CHAT_IDS.index(stem)]


def _turn() -> Turn:
    return _case().turns[0]


# ── 케이스 JSON의 대역이 실제 provider 호출과 맞는가 ──────────────────────
#
# 대역이 안 맞으면 그 케이스는 유료 회차에서 도구가 전부 실패한 채 끝납니다.
# 무료로 먼저 잡습니다.


async def test_linear_케이스의_대역이_실제_팀_조회_문서와_맞는다() -> None:
    transport = Transport(transport=provider_transport(_case_file("provider-linear-issue-lookup")))

    teams = await options.list_teams(transport, EVAL_TOKEN)

    assert teams[0]["key"] == "APP"


async def test_linear_케이스의_대역이_실제_이슈_검색_문서와_맞는다() -> None:
    transport = Transport(transport=provider_transport(_case_file("provider-linear-issue-lookup")))

    found = await issues.search_by_title(transport, EVAL_TOKEN, "SSE")

    assert found[0]["identifier"] == "APP-402"


async def test_github_케이스의_대역이_실제_저장소_목록_경로와_맞는다() -> None:
    transport = Transport(transport=provider_transport(_case_file("provider-github-issue-lookup")))

    repos = await github.list_repos(transport, EVAL_TOKEN)

    assert repos[0]["full_name"] == "heymoa/heymoa-agent"


async def test_github_케이스의_대역이_실제_이슈_검색_경로와_맞는다() -> None:
    """쿼리스트링도 요청 문자열에 들어갑니다. 경로만 보는 대역이면 여기서 갈립니다."""
    transport = Transport(transport=provider_transport(_case_file("provider-github-issue-lookup")))

    items = await github.search_issues(transport, EVAL_TOKEN, "콜백", "heymoa/heymoa-agent")

    assert items[0]["number"] == 12


# ── 대역의 실패 경로 ─────────────────────────────────────────────────────


async def test_400을_준_stub은_실제_호출에서_실패가_된다() -> None:
    """상태 코드를 적어 두고도 성공으로 읽히면 실패 케이스를 못 씁니다."""
    case = _case(external=[{"match": ["query Teams"], "status": 400, "json": {"message": "안 됨"}}])
    transport = Transport(transport=provider_transport(case))

    with pytest.raises(FailureError, match="400"):
        await options.list_teams(transport, EVAL_TOKEN)


async def test_401을_준_stub은_연동_만료_문구가_된다() -> None:
    case = _case(external=[{"match": ["query Teams"], "status": 401, "json": {}}])
    transport = Transport(transport=provider_transport(case))

    with pytest.raises(FailureError, match=EXPIRED):
        await options.list_teams(transport, EVAL_TOKEN)


async def test_겹치는_stub은_먼저_적은_것이_이긴다() -> None:
    """뒤에 적은 것이 이기면 케이스에 좁은 응답을 덧붙일 수가 없습니다."""
    case = _case(
        external=[
            {"match": ["query Teams"], "json": {"data": {"teams": {"nodes": [{"key": "먼저"}]}}}},
            {"match": ["query"], "json": {"data": {"teams": {"nodes": [{"key": "나중"}]}}}},
        ]
    )
    transport = Transport(transport=provider_transport(case))

    teams = await options.list_teams(transport, EVAL_TOKEN)

    assert teams[0]["key"] == "먼저"


async def test_모르는_요청은_도구_실패로_모델에게_전해진다() -> None:
    """`UnexpectedRequestError`가 `AssertionError`라도 호출 경계에서 `FailureError`가 됩니다.

    회차를 그 자리에서 멈추지는 못합니다. 대신 그 도구가 error로 끝나서
    `rule_tools_finished`가 빨개집니다.
    """
    case = _case(external=[{"match": ["절대 안 맞는 말"], "json": {}}])
    transport = Transport(transport=provider_transport(case))

    with pytest.raises(FailureError, match="UnexpectedRequestError"):
        await options.list_teams(transport, EVAL_TOKEN)


# ── 승인 루프 ────────────────────────────────────────────────────────────


class _ScriptedSession(AgentSession):
    """미리 적어 둔 조각을 순서대로 흘립니다. 마지막 조각은 계속 반복합니다."""

    def __init__(self, chunks: list[list[TurnEvent]]) -> None:
        self._chunks = chunks
        self.resumes: list[ApprovalDecision | None] = []

    def stream(self, resume: ApprovalDecision | None = None) -> AsyncGenerator[TurnEvent, None]:
        self.resumes.append(resume)
        chunk = self._chunks[min(len(self.resumes) - 1, len(self._chunks) - 1)]

        async def flow() -> AsyncGenerator[TurnEvent, None]:
            for event in chunk:
                yield event

        return flow()


class _FakeRunner:
    """`_run_turn`이 부르는 것은 `session()` 하나입니다."""

    def __init__(self, chunks: list[list[TurnEvent]]) -> None:
        self.session_obj = _ScriptedSession(chunks)

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        yield self.session_obj


def _requested(tool: str = "linear.create_issue", call_id: str = "c1") -> ApprovalRequested:
    return ApprovalRequested(ApprovalRequest("a1", call_id, tool, "이슈를 만듭니다"))


async def _run(case: ChatCase, chunks: list[list[TurnEvent]]) -> tuple[TurnRun, _FakeRunner]:
    runner = _FakeRunner(chunks)
    run = await _run_turn(
        cast(LangGraphAgentRunner, runner), case, "무엇이 정해졌나요?", [], MetricRows()
    )
    return run, runner


async def test_승인_요청이_끝없이_오면_정해진_횟수에서_끊는다() -> None:
    """안 끊으면 승인 루프가 도는 동안 유료 회차가 안 끝납니다."""
    session = _ScriptedSession([[_requested()]])

    await _stream(session, _case(approves=True))

    assert len(session.resumes) == MAX_APPROVALS + 1


async def test_끊긴_승인은_대기로_남아_규칙이_빨개진다() -> None:
    """끊고 나서 조용하면 도구를 안 돈 턴이 초록으로 보고됩니다."""
    run, _ = await _run(
        _case(approves=True), [[ToolStarted("c1", "linear.create_issue"), _requested()]]
    )

    assert run.approval_pending == "linear.create_issue"


async def test_승인을_안_허용하면_한_번만_스트리밍한다() -> None:
    session = _ScriptedSession([[_requested()]])

    await _stream(session, _case(approves=False))

    assert session.resumes == [None]


async def test_승인을_안_허용해도_그_조각의_이벤트는_안_버린다() -> None:
    """이벤트를 버리면 승인 앞까지 무엇을 했는지가 결과에서 사라집니다."""
    chunk: list[TurnEvent] = [
        TextDelta("이슈를 만들게요."),
        ToolStarted("c1", "linear.create_issue"),
        _requested(),
    ]

    events = await _stream(_ScriptedSession([chunk]), _case(approves=False))

    assert events == chunk


async def test_승인을_받은_도구는_대기에서_빠진다() -> None:
    """`ToolFinished`가 왔는데도 대기로 남으면 성공한 턴이 영원히 빨간불입니다."""
    run, _ = await _run(
        _case(approves=True),
        [
            [ToolStarted("c1", "linear.create_issue"), _requested()],
            [ToolFinished("c1", ToolStatus.SUCCESS, "만들었습니다"), TurnFinished("m1", "끝")],
        ],
    )

    assert run.approval_pending is None


async def test_승인을_이어_받을_때_결정을_넘긴다() -> None:
    """`None`으로 다시 부르면 같은 턴이 처음부터 다시 돕니다."""
    _, runner = await _run(
        _case(approves=True),
        [[_requested()], [TurnFinished("m1", "끝")]],
    )

    assert runner.session_obj.resumes == [None, ApprovalDecision.APPROVED]


# ── 턴 집계 ──────────────────────────────────────────────────────────────


async def test_공백만_있는_델타는_첫_텍스트로_안_친다() -> None:
    """런타임의 `mark_output`과 같은 정의여야 프리앰블 판정이 지표와 안 갈립니다."""
    run, _ = await _run(
        _case(),
        [
            [
                TextDelta("  \n"),
                TextDelta("먼저 찾아볼게요."),
                ToolStarted("c1", "transcripts.search"),
            ]
        ],
    )

    assert run.first_text_at == 1


async def test_같은_도구를_두_번_부르면_첫_시작을_지킨다() -> None:
    """뒤 호출로 덮으면 프리앰블 뒤에 나온 두 번째 호출 때문에 통과합니다."""
    run, _ = await _run(
        _case(),
        [
            [
                ToolStarted("c1", "transcripts.search", args={"query": "배포"}),
                TextDelta("한 번 더 찾아볼게요."),
                ToolStarted("c2", "transcripts.search", args={"query": "롤백"}),
            ]
        ],
    )

    assert run.tool_starts == {"transcripts.search": 0}


async def test_같은_도구의_인자는_부른_만큼_다_담는다() -> None:
    run, _ = await _run(
        _case(),
        [
            [
                ToolStarted("c1", "transcripts.search", args={"query": "배포"}),
                ToolStarted("c2", "transcripts.search", args={"query": "롤백"}),
            ]
        ],
    )

    assert run.tool_args["transcripts.search"] == [{"query": "배포"}, {"query": "롤백"}]


async def test_시작을_못_본_도구의_결과는_이름을_지어내지_않는다() -> None:
    """이름을 붙여 버리면 안 부른 도구가 성공으로 집계됩니다."""
    run, _ = await _run(_case(), [[ToolFinished("모르는id", ToolStatus.SUCCESS, "무언가")]])

    assert run.results == [("?", ToolStatus.SUCCESS, "무언가")]


# ── 판정이 왕복 뒤에도 같은가 ────────────────────────────────────────────
#
# `scripts/run_chatbot_eval.py`가 `TurnRun(**asdict(run))`을 합니다. Langfuse를 거치면
# 그 사이에 JSON 직렬화가 한 번 더 끼어서 `ToolStatus`가 문자열로 돌아옵니다.


def _roundtrip(run: TurnRun) -> TurnRun:
    payload: dict[str, Any] = json.loads(json.dumps(asdict(run), ensure_ascii=False))
    return TurnRun(**payload)


def _finished_run() -> TurnRun:
    return TurnRun(
        answer="APP-402는 Todo입니다.",
        tools=["linear.search_issues"],
        results=[("linear.search_issues", ToolStatus.SUCCESS, "이슈 1건")],
        failed=None,
        contexts=["근거"],
        metrics={"first_token_ms": "1200", "reasoning_tokens": "384"},
    )


def _expects_search() -> Turn:
    return _case(turns=[{"user": "?", "expect": {"tools": ["linear.search_issues"]}}]).turns[0]


def test_status가_enum이든_문자열이든_같게_판정한다() -> None:
    """`ToolStatus.SUCCESS`와 `"success"`가 갈리면 Langfuse 회차만 조용히 빨개집니다."""
    turn = _expects_search()
    verdicts = [
        rule_tools_finished(_finished_run(), turn, _case()),
        rule_tools_finished(_roundtrip(_finished_run()), turn, _case()),
    ]

    assert verdicts == [True, True]


def test_왕복_뒤에도_추론_토큰_판정이_같다() -> None:
    case = _case(reasoning_ceiling=600)

    assert rule_reasoning_budget(_roundtrip(_finished_run()), _turn(), case) is True


# ── 실행 캐시의 경계 ─────────────────────────────────────────────────────


async def test_취소는_캐시에_안_담겨_다음_소비자에게_안_되살아난다() -> None:
    """`except Exception`이 `BaseException`으로 넓어지면 여기가 빨개집니다.

    취소를 담으면 그 뒤의 소비자가 자기와 무관한 취소를 받습니다.
    """
    once: Once[str, str] = Once()

    async def cancelled() -> str:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await once.run("케이스", cancelled)

    assert await once.run("케이스", _answer) == "답"


async def test_키가_같으면_다른_maker를_줘도_처음_것을_돌려준다() -> None:
    """캐시의 열쇠는 키뿐입니다. 케이스 이름이 겹치면 남의 결과를 받습니다."""
    once: Once[str, str] = Once()
    await once.run("케이스", _answer)

    async def other() -> str:
        return "다른 답"

    assert await once.run("케이스", other) == "답"


def test_케이스_이름은_겹치지_않는다() -> None:
    """`run_chat` 캐시의 열쇠가 `case.name`입니다. 겹치면 뒤 케이스가 앞 케이스의
    실행 결과로 채점됩니다 — 모델은 한 번도 안 불리고 초록이 될 수 있습니다.
    """
    names = [case.name for case in CHAT_CASES]

    assert sorted(names) == sorted(set(names))


async def _answer() -> str:
    return "답"
