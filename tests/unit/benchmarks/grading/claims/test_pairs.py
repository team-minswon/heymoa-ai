"""요약 짝비교를 순서 바꿔 두 번 묻고 요약 id 로 되돌려 모으는지 봅니다."""

from dataclasses import replace

import httpx

from benchmarks.grading.claims.model_io.inputs import EvidenceScope, Span, Summary
from benchmarks.grading.claims.pairs import PairResult, compare_summaries
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.grading.claims.fixtures.samples import PAIR, judge_model


class _FirstCallFails(ToolCallGateway):
    """첫 순서만 외부 호출 실패를 내고 둘째 순서는 정상 응답합니다."""

    def __init__(self, answer: dict[str, object]) -> None:
        super().__init__(answer, name="PairComparison")
        self.attempts = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.attempts += 1
        if self.attempts == 1:
            raise RuntimeError("첫 호출 실패")
        return await super().handle_async_request(request)


def _answer(fact: str, coverage: str = "같음", lines: list[int] | None = None) -> dict[str, object]:
    return {
        "fact": {"reason": "[1] 과 어긋나지 않습니다", "lines": lines or [1], "better": fact},
        "coverage": {"reason": "[3] 의 담당을 적었습니다", "lines": [3], "better": coverage},
    }


def _gateway(*answers: dict[str, object]) -> ToolCallGateway:
    return ToolCallGateway(list(answers), name="PairComparison")


async def test_순서를_바꿔도_같은_요약을_고르면_그_요약의_승리다() -> None:
    outcome = await compare_summaries(judge_model(_gateway(_answer("가"), _answer("나"))), PAIR)
    assert (outcome.result, outcome.winner) == (PairResult.WIN, "summary-a")


async def test_순서를_바꾸면_답이_엇갈리는_것은_순서_불일치다() -> None:
    outcome = await compare_summaries(judge_model(_gateway(_answer("가"), _answer("가"))), PAIR)
    assert outcome.result is PairResult.ORDER_MISMATCH


async def test_두_번_모두_같음이면_동등이다() -> None:
    gateway = _gateway(_answer("같음"), _answer("같음"))
    outcome = await compare_summaries(judge_model(gateway), PAIR)
    assert outcome.result is PairResult.TIE


async def test_사실이_같음이면_빠짐_기준으로_정한다() -> None:
    gateway = _gateway(_answer("같음", "나"), _answer("같음", "가"))
    outcome = await compare_summaries(judge_model(gateway), PAIR)
    assert outcome.winner == "summary-b"


async def test_두_답_중_하나가_검사를_어기면_판정_실패다() -> None:
    gateway = _gateway(_answer("가"), _answer("나", lines=[99]))
    outcome = await compare_summaries(judge_model(gateway), PAIR)
    assert outcome.result is PairResult.JUDGE_FAILED


async def test_첫_외부_호출이_터져도_둘째_순서를_부르고_성공_응답을_보존한다() -> None:
    gateway = _FirstCallFails(_answer("나"))
    outcome = await compare_summaries(judge_model(gateway), PAIR)
    assert gateway.attempts == 2
    assert outcome.result is PairResult.JUDGE_FAILED
    assert outcome.answers[1].raw is not None


async def test_판정_실패를_승패로_바꾸지_않는다() -> None:
    gateway = _gateway(_answer("가"), _answer("나", lines=[99]))
    outcome = await compare_summaries(judge_model(gateway), PAIR)
    assert outcome.winner is None


async def test_원시_응답_둘을_보존한다() -> None:
    outcome = await compare_summaries(judge_model(_gateway(_answer("가"), _answer("나"))), PAIR)
    assert [answer.raw is not None for answer in outcome.answers] == [True, True]


async def test_두_번째_호출은_요약_순서를_바꿔_싣는다() -> None:
    gateway = _gateway(_answer("가"), _answer("나"))
    await compare_summaries(judge_model(gateway), PAIR)
    assert f"<요약_가>{PAIR.second.text}</요약_가>" in str(gateway.requests[1]["messages"])


async def test_전사가_잘렸으면_부르지_않는다() -> None:
    gateway = _gateway(_answer("가"))
    cut = replace(PAIR, scope=EvidenceScope(required=Span(1, 3), loaded=Span(1, 2)))
    await compare_summaries(judge_model(gateway), cut)
    assert gateway.calls == 0


async def test_요약이_비었으면_입력_불충분이다() -> None:
    blank = replace(PAIR, second=Summary("summary-b", " "))
    outcome = await compare_summaries(judge_model(_gateway(_answer("가"))), blank)
    assert outcome.result is PairResult.INSUFFICIENT
