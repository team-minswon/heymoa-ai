"""하네스가 provider 턴을 어떻게 다루는가. 모델을 안 부르고 이음매만 봅니다."""

from typing import Any

import httpx
import pytest

from heymoa.domain.value_objects.approval import ApprovalDecision
from tests.evaluation.chatbot.harness import (
    UnexpectedRequestError,
    approval_resume,
    provider_transport,
)
from tests.evaluation.chatbot.loading import ChatCase, build_case
from tests.evaluation.chatbot.metrics import MetricRows, number, parse

LINEAR = "https://api.linear.app/graphql"


def _case(**extra: Any) -> ChatCase:
    raw: dict[str, Any] = {
        "name": "합성 케이스",
        "why": "하네스 검증",
        "profile": "workspace",
        "turns": [{"user": "무엇이 정해졌나요?", "expect": {}}],
    }
    return build_case(raw | extra)


async def _post(case: ChatCase, body: str) -> httpx.Response:
    transport = provider_transport(case)
    async with httpx.AsyncClient(transport=transport) as client:
        return await client.post(LINEAR, content=body.encode())


# ── provider 대역 (케이스 8) ─────────────────────────────────────────────


async def test_케이스가_적은_요청에는_적은_응답을_준다() -> None:
    case = _case(external=[{"match": ["teams"], "json": {"data": {"teams": {"nodes": []}}}}])

    response = await _post(case, '{"query":"query { teams { nodes { id } } }"}')

    assert response.json() == {"data": {"teams": {"nodes": []}}}


async def test_대역이_모르는_요청은_조용한_기본_응답을_안_준다() -> None:
    """빈 결과 성공과 진짜 실패가 안 갈리면 provider 케이스가 무엇도 검증 못 합니다."""
    case = _case(external=[{"match": ["teams"], "json": {"data": {}}}])

    with pytest.raises(UnexpectedRequestError, match="대역이 모르는 요청"):
        await _post(case, '{"query":"mutation { issueCreate { success } }"}')


async def test_연동을_안_적은_케이스는_외부_요청_자체를_거절한다() -> None:
    with pytest.raises(UnexpectedRequestError):
        await _post(_case(), '{"query":"query { teams { nodes { id } } }"}')


# ── 승인 (케이스 9) ──────────────────────────────────────────────────────


def test_승인을_허용한_케이스는_이어_받는다() -> None:
    assert approval_resume(_case(approves=True), requested=True) == ApprovalDecision.APPROVED


def test_승인을_안_허용한_케이스는_대기로_남는다() -> None:
    """자동으로 승인해 버리면 사용자가 막은 쓰기가 평가에서 조용히 실행됩니다."""
    assert approval_resume(_case(approves=False), requested=True) is None


def test_승인_요청이_없으면_이어_받지_않는다() -> None:
    assert approval_resume(_case(approves=True), requested=False) is None


# ── 지표 로그 (케이스 10·11) ─────────────────────────────────────────────

METRIC_LINE = (
    "실행 지표: feature=chat run_key=eval-1 first_token_ms=1420 total_ms=9100 entry_ms=12 "
    "reasoning_tokens=384 output_tokens=712 events=31 tools=2 outcome=ok"
)


def test_지표_줄에서_첫_토큰_시각을_읽는다() -> None:
    assert number(parse(METRIC_LINE), "first_token_ms") == 1420


def test_측정되지_않은_값은_0이_아니라_해당없음이다() -> None:
    """0으로 읽으면 "즉시"가 되어 분포가 거짓말을 합니다."""
    line = METRIC_LINE.replace("first_token_ms=1420", "first_token_ms=없음")

    assert number(parse(line), "first_token_ms") is None


def test_지표_줄이_아예_안_온_턴은_해당없음이다() -> None:
    """줄이 없는 것을 통과로 위조하면 규칙이 조용히 무음이 됩니다."""
    assert number(MetricRows().last(), "reasoning_tokens") is None


def test_지표가_아닌_로그_줄은_안_담는다() -> None:
    assert parse("Agent 턴이 실패했습니다: chat_id=eval-1") is None


def test_추론_토큰을_읽는다() -> None:
    assert number(parse(METRIC_LINE), "reasoning_tokens") == 384
