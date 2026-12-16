"""주장 단위 판정 결과에서 환각·정보 손실·관계 지표를 셉니다.

**라벨 밖 상태를 0 으로 세지 않습니다**(`judge-prompt-principles.md` 「라벨 밖 상태」). 판정함만 분모에 들고,
해당 없음은 제외 수로, 입력 불충분·판정 실패는 결측 수로 따로 싣습니다. 분모가 0 이면 값을 비웁니다.
등급 기반 `헛것률` 과 한 이름으로 섞지 않게 주장 기준 지표는 이름을 따로 둡니다.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from pydantic import BaseModel

from benchmarks.grading.claims.judging import ClaimRole
from benchmarks.grading.claims.model_io.outputs import (
    ClaimCoverage,
    ClaimLabel,
    ConditionsFit,
    CoverageLabel,
    JudgmentFit,
    PairSummary,
    RelationLabel,
    RelationValidity,
    SupportLabel,
)
from benchmarks.grading.claims.pairs import PairResult
from benchmarks.grading.claims.tasks import Outcome, Verdict, is_supported
from benchmarks.grading.claims.templates import ClaimTask
from benchmarks.grading.grades import ClaimRecord
from benchmarks.report.measures.measure import Measure

__all__ = [
    "LabeledClaim",
    "ReferenceClaim",
    "claim_label_measures",
    "claim_measures",
    "hallucination_measures",
    "loss_measures",
    "pair_measures",
    "relation_measures",
    "summary_loss_rate",
    "unsupported_claim_rate",
]

_LAYER = 2
"""spec 「판정의 세 층」의 판정자 층입니다."""

_HALLUCINATED = frozenset({SupportLabel.UNSUPPORTED, SupportLabel.CONTRADICTED})
_MISSING = frozenset({Outcome.INSUFFICIENT, Outcome.JUDGE_FAILED, Outcome.DECOMPOSITION_FAILED})


@dataclass(frozen=True, slots=True)
class LabeledClaim:
    """후보 주장 하나의 라벨 판정과, 그 주장에 인용이 있었나입니다."""

    verdict: Verdict[ClaimLabel]
    cited: bool


@dataclass(frozen=True, slots=True)
class ReferenceClaim:
    """기준 요약의 주장 하나입니다. 전사 지지 판정과 후보 요약 포함 판정입니다."""

    support: Verdict[ClaimLabel]
    coverage: Verdict[ClaimCoverage] | None
    """유효 기준 주장이 아니라 부르지 않았으면 비어 있습니다. 유효 기준 주장인데 비어 있으면 결측입니다."""

    recovered_by_proposal: bool = False
    """기준 주장의 전사 근거가 누적 명제 인용에도 남아 있나입니다."""


def claim_measures(
    records: Sequence[ClaimRecord], tasks: frozenset[ClaimTask]
) -> tuple[Measure, ...]:
    """`claims.jsonl` 에서 자리가 부르는 과제의 지표를 셉니다. 과제마다 판정이 0건이어도 행을 둡니다."""
    measures: list[Measure] = []
    if tasks & {ClaimTask.LABEL, ClaimTask.COVERAGE}:
        measures.append(_decomposition_failures(records))
    if ClaimTask.LABEL in tasks:
        measures += hallucination_measures(_labeled(records, ClaimRole.CANDIDATE))
    if ClaimTask.COVERAGE in tasks:
        measures += _loss_of(records)
    if ClaimTask.RELATION in tasks:
        relations = (_verdict(r, RelationValidity) for r in records if r.task == ClaimTask.RELATION)
        measures += relation_measures(tuple(relations))
    if ClaimTask.PAIR in tasks:
        pairs = (_verdict(r, PairSummary) for r in records if r.task == ClaimTask.PAIR)
        measures += pair_measures(tuple(pairs))
    return tuple(measures)


def summary_loss_rate(records: Sequence[ClaimRecord]) -> Measure:
    """정보 손실률 하나입니다. 짝 비교가 회의마다 부릅니다."""
    return _loss_of(records)[0]


def unsupported_claim_rate(records: Sequence[ClaimRecord]) -> Measure:
    """제품 산출의 주장 헛것률(근거 없음 + 전사와 모순 / 판정함) 하나입니다. 짝 비교가 회의마다 부릅니다."""
    return hallucination_measures(_labeled(records, ClaimRole.CANDIDATE))[0]


def claim_label_measures(records: Sequence[ClaimRecord]) -> tuple[Measure, ...]:
    """제품 산출 주장의 라벨 분포입니다. 연구 보고서의 관측 절이 한 줄로 싣습니다."""
    tally = _tally(claim.verdict for claim in _labeled(records, ClaimRole.CANDIDATE))
    return _label_shares(tally)


def hallucination_measures(claims: Sequence[LabeledClaim]) -> tuple[Measure, ...]:
    """주장 헛것률(근거 없음 + 전사와 모순 / 판정함), 라벨 분포, 인용 정확도입니다."""
    tally = _tally(claim.verdict for claim in claims)
    return (
        _share("주장 헛것률", "주장", tally, lambda output: output.label in _HALLUCINATED),
        *_label_shares(tally),
        _citation_accuracy(claims),
    )


def _label_shares(tally: "_Tally[ClaimLabel]") -> tuple[Measure, ...]:
    return tuple(
        _share(f"주장 라벨 비율: {label.value}", "주장", tally, _has_label(label))
        for label in SupportLabel
    )


def loss_measures(references: Sequence[ReferenceClaim]) -> tuple[Measure, ...]:
    """정보 손실률과 누락 종류별 분포, 기준 오류·기준 결측 수입니다.

    손실률 = 포함 판정이 판정함인 유효 기준 주장 중 포함됨이 아닌 수 ÷ 그 판정 수. 부분 점수는 두지 않습니다.
    빈 산출에 호출부가 기록한 빠짐도 판정함이라 분자·분모에 듭니다.
    """
    supports = _tally(reference.support for reference in references)
    valid = [reference for reference in references if _is_valid_reference(reference)]
    errors = len(supports.judged) - len(valid)
    reference_missing = supports.missing + supports.excluded
    not_called: Verdict[ClaimCoverage] = Verdict(Outcome.JUDGE_FAILED, "포함 판정 없음", None)
    coverage = _tally(reference.coverage or not_called for reference in valid)
    coverage = _Tally(coverage.judged, coverage.missing, errors + reference_missing)
    lost = tuple(
        reference
        for reference in valid
        if reference.coverage is not None
        and reference.coverage.outcome is Outcome.JUDGED
        and reference.coverage.output is not None
        and reference.coverage.output.label is not CoverageLabel.COVERED
    )
    lost_tally = _Tally(lost, 0, 0)
    total = len(references)
    return (
        _share(
            "정보 손실률",
            "기준 주장",
            coverage,
            lambda output: output.label is not CoverageLabel.COVERED,
        ),
        *(
            _share(f"누락 비율: {label.value}", "기준 주장", coverage, _has_label(label))
            for label in (CoverageLabel.PARTIAL, CoverageLabel.MISSING, CoverageLabel.REVERSED)
        ),
        Measure("기준 주장 오류 수", _LAYER, "기준 주장", float(errors), total, 0),
        Measure("기준 주장 결측 수", _LAYER, "기준 주장", float(reference_missing), total, 0),
        _share(
            "손실 원인: 명제 회수 누락 비율",
            "누락된 기준 주장",
            lost_tally,
            lambda reference: not reference.recovered_by_proposal,
        ),
        _share(
            "손실 원인: 요약 단계 누락 비율",
            "누락된 기준 주장",
            lost_tally,
            lambda reference: reference.recovered_by_proposal,
        ),
    )


def pair_measures(verdicts: Sequence[Verdict[PairSummary]]) -> tuple[Measure, ...]:
    """순서를 바꾼 요약 짝비교의 선호와 위치 일관성을 셉니다.

    순서 불일치는 승패에서는 동등으로 세되 별도 일관성 지표에도 남깁니다. 호출 실패와 입력 불충분은
    판정함 분모에서 빠지고 결측으로 셉니다.
    """
    tally = _tally(verdicts)
    return (
        _share(
            "요약 짝비교 후보 선호율",
            "요약 쌍",
            tally,
            lambda output: output.result == PairResult.WIN.value and output.winner == "candidate",
        ),
        _share(
            "요약 짝비교 기준선 선호율",
            "요약 쌍",
            tally,
            lambda output: output.result == PairResult.WIN.value and output.winner == "baseline",
        ),
        _share(
            "요약 짝비교 동등률",
            "요약 쌍",
            tally,
            lambda output: output.result in (PairResult.TIE.value, PairResult.ORDER_MISMATCH.value),
        ),
        _share(
            "요약 짝비교 순서 일관성",
            "요약 쌍",
            tally,
            lambda output: output.result != PairResult.ORDER_MISMATCH.value,
        ),
    )


def relation_measures(verdicts: Sequence[Verdict[RelationValidity]]) -> tuple[Measure, ...]:
    """관계 타당성률(종류와 방향만), 라벨 분포, 판단 상태 적절성 분포, 조건 정확도입니다."""
    tally = _tally(verdicts)
    valid = _Tally(tuple(o for o in tally.judged if o.label is RelationLabel.VALID), 0, 0)
    conditioned = _Tally(tuple(o for o in valid.judged if o.conditions_fit is not None), 0, 0)
    wrong = (RelationLabel.WRONG_KIND, RelationLabel.WRONG_DIRECTION, RelationLabel.UNSUPPORTED)
    return (
        _share("관계 타당성률", "관계", tally, _has_label(RelationLabel.VALID)),
        *(
            _share(f"관계 라벨 비율: {label.value}", "관계", tally, _has_label(label))
            for label in wrong
        ),
        *(
            _share(f"판단 상태: {fit.value}", "타당한 관계", valid, _has_judgment(fit))
            for fit in JudgmentFit
        ),
        _share(
            "조건 정확도",
            "조건을 판정한 관계",
            conditioned,
            lambda output: output.conditions_fit is ConditionsFit.FITS,
        ),
    )


@dataclass(frozen=True, slots=True)
class _Tally[T]:
    """판정 결과를 분모에 드는 판정함·결측·제외로 가른 것입니다."""

    judged: tuple[T, ...]
    missing: int
    excluded: int


class _Labeled(Protocol):
    @property
    def label(self) -> object: ...


def _tally[T: BaseModel](verdicts: Iterable[Verdict[T]]) -> _Tally[T]:
    listed = tuple(verdicts)
    judged = tuple(
        verdict.output
        for verdict in listed
        if verdict.outcome is Outcome.JUDGED and verdict.output is not None
    )
    missing = sum(1 for verdict in listed if verdict.outcome in _MISSING)
    excluded = sum(1 for verdict in listed if verdict.outcome is Outcome.NOT_APPLICABLE)
    return _Tally(judged, missing, excluded)


def _share[T](name: str, unit: str, tally: _Tally[T], hit: Callable[[T], bool]) -> Measure:
    count = len(tally.judged)
    value = sum(1 for output in tally.judged if hit(output)) / count if count else None
    reason = "" if count else "판정함이 0건"
    return Measure(name, _LAYER, unit, value, count, tally.missing, reason, excluded=tally.excluded)


def _citation_accuracy(claims: Sequence[LabeledClaim]) -> Measure:
    """인용이 뒷받침함 ÷ (인용이 뒷받침함 + 전사 다른 곳이 뒷받침함). 인용이 있는 주장만 봅니다."""
    cited = _tally(claim.verdict for claim in claims if claim.cited)
    supported = tuple(o for o in cited.judged if o.label is not None and o.label.is_supported())
    outside = len(cited.judged) - len(supported)
    tally = _Tally(supported, cited.missing, cited.excluded + outside)
    return _share("인용 정확도", "인용이 있는 주장", tally, _has_label(SupportLabel.CITED))


def _is_valid_reference(reference: ReferenceClaim) -> bool:
    """전사가 뒷받침하는 기준 주장인가입니다. 이것만 손실률의 분모 후보입니다."""
    return is_supported(reference.support)


def _decomposition_failures(records: Sequence[ClaimRecord]) -> Measure:
    """산출·기준 요약을 주장으로 나누지 못한 수입니다. 주장 0개와 달리 결측입니다."""
    tries = [r for r in records if r.task == ClaimTask.DECOMPOSITION]
    failed = sum(1 for r in tries if r.outcome == Outcome.DECOMPOSITION_FAILED.value)
    return Measure("분해 실패 수", _LAYER, "산출", float(failed), len(tries), failed)


def _labeled(records: Sequence[ClaimRecord], role: ClaimRole) -> tuple[LabeledClaim, ...]:
    return tuple(
        LabeledClaim(_verdict(r, ClaimLabel), bool(r.cited))
        for r in records
        if r.task == ClaimTask.LABEL and r.role == role.value
    )


def _loss_of(records: Sequence[ClaimRecord]) -> tuple[Measure, ...]:
    """기준 주장마다 전사 지지와 후보 포함 판정을 짝지어 손실률을 셉니다. 기준 요약이 없으면 행마다 그 사유입니다."""
    coverage: dict[tuple[str, str, str | None], tuple[Verdict[ClaimCoverage], bool]] = {
        (r.condition, r.case_id, r.claim_id): (
            _verdict(r, ClaimCoverage),
            bool(r.recovered_by_proposal),
        )
        for r in records
        if r.task == ClaimTask.COVERAGE and r.claim_id is not None
    }
    references = tuple(
        ReferenceClaim(
            _verdict(r, ClaimLabel),
            coverage.get((r.condition, r.case_id, r.claim_id), (None, False))[0],
            coverage.get((r.condition, r.case_id, r.claim_id), (None, False))[1],
        )
        for r in _reference_labels(records)
    )
    uncomputed = [r.reason for r in records if r.outcome == Outcome.NOT_COMPUTABLE.value]
    measures = loss_measures(references)
    if references or not uncomputed:
        return measures
    return tuple(replace(m, value=None, reason=uncomputed[0]) for m in measures)


def _reference_labels(records: Sequence[ClaimRecord]) -> tuple[ClaimRecord, ...]:
    return tuple(
        r for r in records if r.task == ClaimTask.LABEL and r.role == ClaimRole.REFERENCE.value
    )


def _verdict[T: BaseModel](record: ClaimRecord, schema: type[T]) -> Verdict[T]:
    output = schema.model_validate(record.output) if record.output is not None else None
    return Verdict(Outcome(record.outcome), record.reason, output, record.raw)


def _has_label(label: object) -> Callable[[_Labeled], bool]:
    return lambda output: output.label is label


def _has_judgment(fit: JudgmentFit) -> Callable[[RelationValidity], bool]:
    return lambda output: output.judgment_fit is fit
