"""요약 짝비교(과제 5)를 순서 바꿔 두 번 묻고 요약 id 로 되돌려 모읍니다.

보조 지표입니다. 원시 응답 둘과 동등·순서 불일치·판정 실패·입력 불충분을 따로 보존하고, 실패와 결측을
무승부로 바꾸지 않습니다. 순서 불일치를 승패 집계에서 동등으로 세는 것은 집계하는 쪽의 일입니다.
"""

from dataclasses import dataclass
from enum import StrEnum

from langchain_core.language_models import BaseChatModel

from benchmarks.grading.claims.checks import check_pair
from benchmarks.grading.claims.model_io.inputs import PairInput, Summary
from benchmarks.grading.claims.model_io.outputs import PairComparison, Preference
from benchmarks.grading.claims.model_io.rendering import render_pair
from benchmarks.grading.claims.tasks import Outcome, Verdict, ask_claim_judge, checked_output
from benchmarks.grading.claims.templates import ClaimPromptSnapshot

__all__ = ["PairResult", "compare_summaries"]


class PairResult(StrEnum):
    WIN = "승리"
    TIE = "동등"
    ORDER_MISMATCH = "순서 불일치"
    JUDGE_FAILED = "판정 실패"
    INSUFFICIENT = "입력 불충분"


@dataclass(frozen=True, slots=True)
class PairOutcome:
    result: PairResult
    winner: str | None
    """승리일 때만 이긴 요약의 id 입니다."""

    answers: tuple[Verdict[PairComparison], ...]
    """부른 순서대로의 답입니다. 입력 불충분이면 부르지 않아 비어 있습니다."""


async def compare_summaries(
    model: BaseChatModel, subject: PairInput, snapshot: ClaimPromptSnapshot | None = None
) -> PairOutcome:
    """전사가 잘렸거나 요약이 비면 부르지 않고 입력 불충분으로 기록합니다."""
    if not subject.is_complete():
        return PairOutcome(PairResult.INSUFFICIENT, None, ())
    orders = ((subject.first, subject.second), (subject.second, subject.first))
    answers = tuple(
        [await _compare_order(model, subject, first, second, snapshot) for first, second in orders]
    )
    outputs = [answer.output for answer in answers if answer.output is not None]
    if len(outputs) < len(answers):
        return PairOutcome(PairResult.JUDGE_FAILED, None, answers)
    picks = {_pick(output, *order) for output, order in zip(outputs, orders, strict=True)}
    if len(picks) > 1:
        return PairOutcome(PairResult.ORDER_MISMATCH, None, answers)
    (winner,) = picks
    return PairOutcome(PairResult.TIE if winner is None else PairResult.WIN, winner, answers)


async def _compare_order(
    model: BaseChatModel,
    subject: PairInput,
    first: Summary,
    second: Summary,
    snapshot: ClaimPromptSnapshot | None,
) -> Verdict[PairComparison]:
    """한 순서의 외부 호출 실패를 다른 순서와 격리하고 원시 성공 응답을 보존합니다."""
    try:
        return await _compare(model, subject, first, second, snapshot)
    except Exception as error:  # noqa: BLE001 — 실패한 순서만 판정 실패로 남깁니다.
        return Verdict(Outcome.JUDGE_FAILED, f"{type(error).__name__}: {error}", None)


async def _compare(
    model: BaseChatModel,
    subject: PairInput,
    first: Summary,
    second: Summary,
    snapshot: ClaimPromptSnapshot | None,
) -> Verdict[PairComparison]:
    answer = await ask_claim_judge(
        model, PairComparison, render_pair(subject, first, second, snapshot)
    )
    checked = checked_output(answer, lambda output: check_pair(output, subject))
    if isinstance(checked, Verdict):
        return checked
    reason = f"사실: {checked.fact.reason} / 빠짐: {checked.coverage.reason}"
    return Verdict(Outcome.JUDGED, reason, checked, answer.raw)


def _pick(output: PairComparison, first: Summary, second: Summary) -> str | None:
    """답 하나가 고른 요약 id 입니다. 사실 기준이 같음일 때만 빠짐 기준을 보고, 둘 다 같음이면 비어 있습니다."""
    better = (
        output.coverage.better if output.fact.better is Preference.EQUAL else output.fact.better
    )
    return {Preference.FIRST: first.summary_id, Preference.SECOND: second.summary_id}.get(better)
