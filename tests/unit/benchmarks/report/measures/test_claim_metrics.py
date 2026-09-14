"""주장 단위 판정 결과에서 환각·정보 손실·관계 지표를 세는지 봅니다."""

from collections.abc import Sequence

from benchmarks.grading.claims.model_io.outputs import (
    ClaimCoverage,
    ClaimLabel,
    ConditionsFit,
    CoverageLabel,
    JudgedStatus,
    JudgmentFit,
    LabelStatus,
    PairSummary,
    RelationLabel,
    RelationValidity,
    SupportLabel,
)
from benchmarks.grading.claims.tasks import Outcome, Verdict, cover_claim
from benchmarks.report.measures.claim_metrics import (
    LabeledClaim,
    ReferenceClaim,
    hallucination_measures,
    loss_measures,
    pair_measures,
    relation_measures,
)
from benchmarks.report.measures.measure import Measure
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.grading.claims.fixtures.samples import EMPTY_CANDIDATE, judge_model


def _measure(measures: Sequence[Measure], name: str) -> Measure:
    return next(measure for measure in measures if measure.name == name)


def _failed[T: (ClaimLabel, ClaimCoverage, RelationValidity)](
    outcome: Outcome = Outcome.JUDGE_FAILED,
) -> Verdict[T]:
    return Verdict(outcome, "판정자 답이 검사를 어겼습니다", None)


def _label(label: SupportLabel, *, cited: bool = True) -> LabeledClaim:
    output = ClaimLabel(reason="[1]", status=LabelStatus.JUDGED, label=label, evidence_numbers=[1])
    return LabeledClaim(Verdict(Outcome.JUDGED, output.reason, output), cited)


def _unlabeled(outcome: Outcome) -> LabeledClaim:
    return LabeledClaim(_failed(outcome), True)


def _covered(label: CoverageLabel) -> Verdict[ClaimCoverage]:
    output = ClaimCoverage(
        reason="[1]", status=JudgedStatus.JUDGED, label=label, sentence_numbers=[1]
    )
    return Verdict(Outcome.JUDGED, output.reason, output)


def _reference(
    coverage: CoverageLabel | Verdict[ClaimCoverage], *, recovered: bool = False
) -> ReferenceClaim:
    support = _label(SupportLabel.CITED).verdict
    verdict = coverage if isinstance(coverage, Verdict) else _covered(coverage)
    return ReferenceClaim(support, verdict, recovered)


def _relation(
    label: RelationLabel = RelationLabel.VALID,
    judgment_fit: JudgmentFit | None = JudgmentFit.FITS,
    conditions_fit: ConditionsFit | None = None,
) -> Verdict[RelationValidity]:
    output = RelationValidity(
        reason="[1]",
        status=JudgedStatus.JUDGED,
        label=label,
        confirmed_kind=None,
        judgment_fit=judgment_fit if label is RelationLabel.VALID else None,
        conditions_fit=conditions_fit,
        evidence_numbers=[1],
    )
    return Verdict(Outcome.JUDGED, output.reason, output)


# 환각


LABELS = (
    _label(SupportLabel.CITED),
    _label(SupportLabel.UNSUPPORTED),
    _label(SupportLabel.CONTRADICTED),
    _label(SupportLabel.ELSEWHERE),
    _unlabeled(Outcome.NOT_APPLICABLE),
    _unlabeled(Outcome.INSUFFICIENT),
    _unlabeled(Outcome.JUDGE_FAILED),
)


def test_주장_헛것률은_판정함_중_근거_없음과_모순의_비율이다() -> None:
    assert _measure(hallucination_measures(LABELS), "주장 헛것률").value == 0.5


def test_해당_없음은_분모에서_빼고_제외로_센다() -> None:
    assert _measure(hallucination_measures(LABELS), "주장 헛것률").excluded == 1


def test_입력_불충분과_판정_실패는_결측으로_센다() -> None:
    assert _measure(hallucination_measures(LABELS), "주장 헛것률").missing == 2


def test_주장_라벨_분포를_라벨마다_싣는다() -> None:
    measures = hallucination_measures(LABELS)
    assert _measure(measures, "주장 라벨 비율: 전사와 모순").value == 0.25


def test_인용_정확도는_인용이_있는_뒷받침된_주장_중_인용이_뒷받침한_비율이다() -> None:
    claims = (
        _label(SupportLabel.CITED),
        _label(SupportLabel.ELSEWHERE),
        _label(SupportLabel.ELSEWHERE),
        _label(SupportLabel.ELSEWHERE, cited=False),
    )
    assert _measure(hallucination_measures(claims), "인용 정확도").value == 1 / 3


def test_판정함이_없으면_헛것률은_값이_없다() -> None:
    measures = hallucination_measures((_unlabeled(Outcome.JUDGE_FAILED),))
    assert _measure(measures, "주장 헛것률").value is None


# 정보 손실


def test_일부만_포함됨도_누락_1건으로_센다() -> None:
    references = (_reference(CoverageLabel.COVERED), _reference(CoverageLabel.PARTIAL))
    assert _measure(loss_measures(references), "정보 손실률").value == 0.5


async def test_빈_산출의_규칙_판정도_손실률에_센다() -> None:
    empty = await cover_claim(
        judge_model(ToolCallGateway({}, name="ClaimCoverage")), EMPTY_CANDIDATE
    )
    references = (_reference(empty), _reference(CoverageLabel.COVERED))
    assert _measure(loss_measures(references), "정보 손실률").value == 0.5


def test_기준_오류는_손실률_분모에서_빠진다() -> None:
    error = ReferenceClaim(_label(SupportLabel.UNSUPPORTED).verdict, None)
    references = (_reference(CoverageLabel.COVERED), error)
    assert _measure(loss_measures(references), "정보 손실률").valid == 1


def test_기준_오류를_따로_센다() -> None:
    error = ReferenceClaim(_label(SupportLabel.CONTRADICTED).verdict, None)
    assert _measure(loss_measures((error,)), "기준 주장 오류 수").value == 1


def test_기준_결측을_기준_오류와_따로_센다() -> None:
    missing = ReferenceClaim(_failed(Outcome.INSUFFICIENT), None)
    assert _measure(loss_measures((missing,)), "기준 주장 결측 수").value == 1


def test_포함_판정의_결측은_분모에서_빼고_결측으로_센다() -> None:
    references = (_reference(CoverageLabel.MISSING), _reference(_failed()))
    assert _measure(loss_measures(references), "정보 손실률").missing == 1


def test_유효_판정이_0이면_손실률을_내지_않는다() -> None:
    error = ReferenceClaim(_label(SupportLabel.UNSUPPORTED).verdict, None)
    assert _measure(loss_measures((error,)), "정보 손실률").value is None


def test_누락_종류별_분포를_싣는다() -> None:
    references = (_reference(CoverageLabel.REVERSED), _reference(CoverageLabel.COVERED))
    assert _measure(loss_measures(references), "누락 비율: 반대로 적힘").value == 0.5


def test_손실_원인을_명제_회수와_요약_단계로_가른다() -> None:
    references = (
        _reference(CoverageLabel.MISSING),
        _reference(CoverageLabel.PARTIAL, recovered=True),
        _reference(CoverageLabel.COVERED, recovered=True),
    )
    measures = loss_measures(references)
    assert _measure(measures, "손실 원인: 명제 회수 누락 비율").value == 0.5
    assert _measure(measures, "손실 원인: 요약 단계 누락 비율").value == 0.5


# 요약 짝비교


def _pair(result: str, winner: str | None = None) -> Verdict[PairSummary]:
    output = PairSummary(result=result, winner=winner, answers=[])
    return Verdict(Outcome.JUDGED, result, output)


def test_순서_불일치는_선호_집계에서_동등으로_센다() -> None:
    verdicts = (
        _pair("승리", "candidate"),
        _pair("승리", "baseline"),
        _pair("동등"),
        _pair("순서 불일치"),
    )
    measures = pair_measures(verdicts)
    assert _measure(measures, "요약 짝비교 후보 선호율").value == 0.25
    assert _measure(measures, "요약 짝비교 기준선 선호율").value == 0.25
    assert _measure(measures, "요약 짝비교 동등률").value == 0.5
    assert _measure(measures, "요약 짝비교 순서 일관성").value == 0.75


# 관계


def test_관계_타당성률은_판정함_중_타당함의_비율이다() -> None:
    verdicts: tuple[Verdict[RelationValidity], ...] = (
        _relation(),
        _relation(RelationLabel.WRONG_KIND),
        _failed(),
    )
    assert _measure(relation_measures(verdicts), "관계 타당성률").value == 0.5


def test_관계_판정_실패는_결측으로_센다() -> None:
    verdicts: tuple[Verdict[RelationValidity], ...] = (_relation(), _failed())
    assert _measure(relation_measures(verdicts), "관계 타당성률").missing == 1


def test_판단_상태_적절성은_타당한_관계_중의_분포다() -> None:
    verdicts = (
        _relation(judgment_fit=JudgmentFit.OVERCONFIDENT),
        _relation(),
        _relation(RelationLabel.UNSUPPORTED),
    )
    assert _measure(relation_measures(verdicts), "판단 상태: 확신이 과함").value == 0.5


def test_조건_정확도는_조건_적절성을_판정한_관계만_분모에_넣는다() -> None:
    verdicts = (
        _relation(conditions_fit=ConditionsFit.FITS),
        _relation(conditions_fit=ConditionsFit.WRONG),
        _relation(),
    )
    assert _measure(relation_measures(verdicts), "조건 정확도").valid == 2


def test_판정한_관계가_없어도_타당성률_행을_두고_값은_비운다() -> None:
    assert _measure(relation_measures(()), "관계 타당성률").value is None
