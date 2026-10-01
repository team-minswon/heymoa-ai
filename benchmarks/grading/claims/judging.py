"""채점이 자리의 산출을 주장 단위로 판정해 `claims.jsonl` 에 남깁니다.

과제 1·2 로 환각·인용 정확도를, 과제 3 으로 회의 요약의 정보 손실을, 과제 4 로 관계 타당성을 잽니다. 무엇을 판정
단위로 내는지는 자리마다 `ClaimSeat` 이 정하고(`benchmarks.grading.seats`), 여기는 순서·결측·격리만 맡습니다.

- 호출 하나가 터지거나 답이 검사를 어기면 그 단위만 판정 실패로 남기고 다음 단위로 갑니다
- 상한에 걸린 뒤의 단위는 판정자를 안 부르고 멈춘 이유를 적은 판정 실패입니다
- 기준 요약의 분해·라벨은 케이스마다 한 번 부르고, 조건마다 같은 판정을 다시 적습니다
- 요약 손실 자리는 짝비교(과제 5)를 순서 바꿔 두 번 부르고 원시 응답과 위치 일관성을 함께 남깁니다
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import Any

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

from benchmarks.budget.meter import Meter
from benchmarks.experiment.recording import Row
from benchmarks.grading.claims.model_io.inputs import (
    CoverageInput,
    DecompositionInput,
    PairInput,
    RelationUnit,
    Statements,
    SummaryLoss,
)
from benchmarks.grading.claims.model_io.outputs import (
    ClaimDecomposition,
    ClaimLabel,
    PairSummary,
    RelationValidity,
)
from benchmarks.grading.claims.pairs import PairOutcome, PairResult, compare_summaries
from benchmarks.grading.claims.sampling import EVERY_CASE, ClaimSampling
from benchmarks.grading.claims.tasks import (
    Claim,
    Outcome,
    Verdict,
    claims_of,
    cover_claim,
    decompose,
    is_supported,
    judge_relation,
    label_claim,
)
from benchmarks.grading.claims.templates import ClaimPromptSnapshot, ClaimTask
from benchmarks.grading.grades import ClaimLog, ClaimRecord

__all__ = ["ClaimCounts", "ClaimRole", "ClaimSeat", "judge_claims"]

_INPUT_TASK = "input"
"""판정 입력을 만들지 못한 줄의 과제 이름입니다. 어느 과제도 부르지 못했습니다."""

_MISSING = frozenset({Outcome.INSUFFICIENT, Outcome.JUDGE_FAILED, Outcome.DECOMPOSITION_FAILED})


class ClaimRole(StrEnum):
    CANDIDATE = "candidate"
    """제품 산출에서 나온 주장이나 관계입니다."""
    REFERENCE = "reference"
    """기준 요약에서 나온 주장입니다."""


@dataclass(frozen=True, slots=True)
class ClaimSeat:
    """자리 하나가 기록 한 줄을 주장 판정 단위로 푸는 법입니다. 비운 칸의 과제는 그 자리에서 부르지 않습니다."""

    statements: Callable[[Row, Any], tuple[Statements, ...]] | None = None
    relations: Callable[[Row, Any], tuple[RelationUnit, ...]] | None = None
    loss: Callable[[Row, Any], SummaryLoss] | None = None
    pair: Callable[[Row, Any, Row | None], PairInput] | None = None

    @property
    def tasks(self) -> frozenset[ClaimTask]:
        """이 자리가 부르는 과제입니다. 보고서가 어느 지표 행을 세울지 고릅니다."""
        found = {
            ClaimTask.LABEL: self.statements is not None,
            ClaimTask.RELATION: self.relations is not None,
            ClaimTask.COVERAGE: self.loss is not None,
            ClaimTask.PAIR: self.pair is not None,
        }
        return frozenset(task for task, present in found.items() if present)


@dataclass(frozen=True, slots=True)
class ClaimCounts:
    judged: int
    missing: int
    """입력 불충분·판정 실패·분해 실패입니다. 해당 없음·규칙 위반·계산 불가는 결측이 아닙니다."""

    skipped_cases: int = 0
    """표본에 들지 않아 주장 판정을 부르지 않은 케이스 수입니다. 결측이 아닙니다(`sampling.py`)."""


@dataclass(frozen=True, slots=True)
class _Labeled:
    """글 하나를 분해하고 주장마다 라벨을 받은 결과입니다."""

    decomposition: Verdict[ClaimDecomposition]
    labels: tuple[tuple[Claim, Verdict[ClaimLabel]], ...]


async def judge_claims(
    seat: ClaimSeat,
    rows: tuple[Row, ...],
    cases: dict[str, Any],
    *,
    model: BaseChatModel,
    meter: Meter,
    log: ClaimLog,
    comparison_rows: Mapping[str, Row] | None = None,
    prompt_snapshot: ClaimPromptSnapshot | None = None,
    sampling: ClaimSampling = EVERY_CASE,
) -> ClaimCounts:
    """표본에 든 케이스의 줄마다 주장 판정 단위를 판정하고 한 줄씩 남깁니다. `log` 는 부르는 쪽이 비워 둡니다.

    표본에 안 든 케이스는 `claims.jsonl` 에 줄을 남기지 않고 건너뛴 케이스 수로만 셉니다.
    """
    judging = _ClaimJudging(model, meter, log, prompt_snapshot)
    every = {row["case_id"] for row in rows}
    chosen = sampling.select(every)
    for row in rows:
        if row["case_id"] not in chosen:
            continue
        baseline = (comparison_rows or {}).get(row["case_id"])
        await judging.judge_row(seat, row, cases[row["case_id"]], baseline)
    return ClaimCounts(judging.judged, judging.missing, len(every) - len(chosen))


class _ClaimJudging:
    def __init__(
        self,
        model: BaseChatModel,
        meter: Meter,
        log: ClaimLog,
        prompt_snapshot: ClaimPromptSnapshot | None,
    ) -> None:
        self._model = model
        self._meter = meter
        self._log = log
        self._prompt_snapshot = prompt_snapshot
        self._references: dict[str, _Labeled] = {}
        self.judged = 0
        self.missing = 0

    async def judge_row(
        self, seat: ClaimSeat, row: Row, case: object, baseline: Row | None = None
    ) -> None:
        """줄 하나의 판정 단위를 풀어 판정합니다. 단위를 못 풀면 그 줄만 판정 실패로 남깁니다."""
        try:
            statements = seat.statements(row, case) if seat.statements else ()
            relations = seat.relations(row, case) if seat.relations else ()
            loss = seat.loss(row, case) if seat.loss else None
            pair = seat.pair(row, case, baseline) if seat.pair else None
        except Exception as error:  # noqa: BLE001 — 입력을 못 만든 줄도 남기고 다음 줄로 갑니다.
            reason = f"판정 입력을 만들지 못했습니다: {type(error).__name__}: {error}"
            self._write(row, "row", _INPUT_TASK, ClaimRole.CANDIDATE, _failed(reason))
            return
        for unit in statements:
            self._write_labeled(row, unit, ClaimRole.CANDIDATE, await self._label(unit))
        for relation in relations:
            verdict = await self._judge_relation(relation)
            self._write(row, relation.unit_id, ClaimTask.RELATION, ClaimRole.CANDIDATE, verdict)
        if loss is not None:
            await self._judge_loss(row, loss)
        if pair is not None:
            await self._judge_pair(row, pair)

    async def _label(self, unit: Statements) -> _Labeled:
        subject = DecompositionInput(unit.sources, unit.lane)
        decomposition = await self._ask(
            partial(decompose, self._model, subject, self._prompt_snapshot),
            Outcome.DECOMPOSITION_FAILED,
        )
        if decomposition.output is None:
            return _Labeled(decomposition, ())
        labels = []
        for claim in claims_of(decomposition):
            label_input = unit.to_label_input(claim.text, claim.origins)
            label = await self._ask(
                partial(label_claim, self._model, label_input, self._prompt_snapshot)
            )
            labels.append((claim, label))
        return _Labeled(decomposition, tuple(labels))

    async def _judge_relation(self, unit: RelationUnit) -> Verdict[RelationValidity]:
        """정의 버전이 다르면 입력 불충분이 규칙 층 거름보다 먼저입니다. 옛 정의로는 `accepts` 도 볼 수 없습니다."""
        subject = unit.subject
        if subject is None:
            return Verdict(Outcome.NOT_APPLICABLE, "끝점이 관계 생성 입력에 없던 명제입니다", None)
        if not subject.is_current_definition():
            return await judge_relation(self._model, subject, self._prompt_snapshot)
        if unit.rejected_by:
            return Verdict(Outcome.RULE_REJECTED, "; ".join(unit.rejected_by), None)
        return await self._ask(partial(judge_relation, self._model, subject, self._prompt_snapshot))

    async def _judge_loss(self, row: Row, loss: SummaryLoss) -> None:
        reference = loss.reference
        if reference is None:
            verdict: Verdict[BaseModel] = Verdict(
                Outcome.NOT_COMPUTABLE, loss.missing_reference, None
            )
            self._write(row, "reference", ClaimTask.COVERAGE, ClaimRole.REFERENCE, verdict)
            return
        case_id = row["case_id"]
        if case_id not in self._references:
            self._references[case_id] = await self._label(reference)
        labeled = self._references[case_id]
        self._write_labeled(row, reference, ClaimRole.REFERENCE, labeled)
        for claim, support in labeled.labels:
            if not is_supported(support):
                continue
            subject = CoverageInput(claim.text, claim.kind, loss.sentences, len(loss.sentences))
            covered = (
                await cover_claim(self._model, subject, self._prompt_snapshot)
                if subject.is_empty_output()
                else await self._ask(
                    partial(cover_claim, self._model, subject, self._prompt_snapshot)
                )
            )
            self._write(
                row,
                reference.unit_id,
                ClaimTask.COVERAGE,
                ClaimRole.REFERENCE,
                covered,
                claim,
                recovered_by_proposal=bool(
                    support.output and set(support.output.evidence_numbers) & loss.proposal_evidence
                ),
            )

    async def _judge_pair(self, row: Row, subject: PairInput) -> None:
        if self._meter.refusal is not None:
            verdict: Verdict[PairSummary] = Verdict(
                Outcome.JUDGE_FAILED, f"채점 멈춤: {self._meter.refusal}", None
            )
        else:
            outcome = await compare_summaries(self._model, subject, self._prompt_snapshot)
            verdict = _pair_verdict(outcome)
        self._write(row, "summary-pair", ClaimTask.PAIR, ClaimRole.CANDIDATE, verdict)

    async def _ask[T: BaseModel](
        self,
        call: Callable[[], Awaitable[Verdict[T]]],
        failed: Outcome = Outcome.JUDGE_FAILED,
    ) -> Verdict[T]:
        """판정자를 한 번 부릅니다. 상한에 걸렸거나 호출이 터지면 부르지 않거나 멈추고 `failed` 로 남깁니다."""
        if self._meter.refusal is not None:
            return Verdict(failed, f"채점 멈춤: {self._meter.refusal}", None)
        try:
            return await call()
        except Exception as error:  # noqa: BLE001 — 한 단위의 실패가 나머지 판정을 막지 않습니다.
            return Verdict(failed, f"{type(error).__name__}: {error}", None)

    def _write_labeled(
        self, row: Row, unit: Statements, role: ClaimRole, labeled: _Labeled
    ) -> None:
        task = ClaimTask.DECOMPOSITION
        self._write(row, unit.unit_id, task, role, labeled.decomposition)
        for claim, label in labeled.labels:
            cited = bool(unit.to_label_input(claim.text, claim.origins).citations)
            self._write(row, unit.unit_id, ClaimTask.LABEL, role, label, claim, cited)

    def _write[T: BaseModel](
        self,
        row: Row,
        unit_id: str,
        task: str,
        role: ClaimRole,
        verdict: Verdict[T],
        claim: Claim | None = None,
        cited: bool | None = None,
        recovered_by_proposal: bool | None = None,
    ) -> None:
        output = verdict.output.model_dump(mode="json") if verdict.output is not None else None
        self._log.append(
            ClaimRecord(
                row["condition"],
                row["case_id"],
                unit_id,
                str(task),
                role.value,
                claim.claim_id if claim else None,
                claim.text if claim else None,
                verdict.outcome.value,
                verdict.reason,
                output,
                verdict.raw,
                cited,
                recovered_by_proposal,
            )
        )
        self.judged += verdict.outcome is Outcome.JUDGED
        self.missing += verdict.outcome in _MISSING


def _failed(reason: str) -> Verdict[BaseModel]:
    return Verdict(Outcome.JUDGE_FAILED, reason, None)


def _pair_verdict(outcome: PairOutcome) -> Verdict[PairSummary]:
    status = {
        PairResult.INSUFFICIENT: Outcome.INSUFFICIENT,
        PairResult.JUDGE_FAILED: Outcome.JUDGE_FAILED,
    }.get(outcome.result, Outcome.JUDGED)
    answers = [answer.output for answer in outcome.answers]
    raw = {"answers": [answer.raw for answer in outcome.answers]}
    reason = "; ".join(answer.reason for answer in outcome.answers) or outcome.result.value
    return Verdict(
        status,
        reason,
        PairSummary(result=outcome.result.value, winner=outcome.winner, answers=answers),
        raw,
    )
