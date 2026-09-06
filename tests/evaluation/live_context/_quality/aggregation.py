from collections.abc import Callable
from functools import partial
from typing import Any

from tests.evaluation.live_context._quality.gates import (
    MIN_MEETING_SESSIONS,
    MIN_PHENOMENON_MEETING_TYPES,
    MIN_PHENOMENON_POSITIVES,
    failures,
)
from tests.evaluation.live_context._quality.models import (
    CaseEvaluation,
    PhenomenonReport,
    QualityReport,
    SliceReport,
    V2EntryReport,
)
from tests.evaluation.live_context.cases import KINDS, PHENOMENA, AnnotatedCase, AnnotationProtocol
from tests.evaluation.live_context.matching import (
    ActualUnit,
    ExpectedUnit,
    MatchReport,
    SampleStatus,
    Score,
    Support,
    match_units,
)


def evaluate_quality(
    evaluations: tuple[CaseEvaluation, ...],
    protocol: AnnotationProtocol,
    *,
    corpus_cases: tuple[AnnotatedCase, ...] | None = None,
) -> QualityReport:
    reports = tuple(_match(evaluation) for evaluation in evaluations)
    supported = sum(report.supported_units for report in reports)
    matched = sum(report.matched_supported_units for report in reports)
    answerable = sum(report.answerable_questions for report in reports)
    resolved = sum(report.resolved_answerable_questions for report in reports)
    durable = sum(
        unit.support is not Support.NON_DURABLE
        for evaluation in evaluations
        for unit in _expected_units(evaluation.case)
    )
    unsupported = sum(
        unit.support is Support.UNSUPPORTED_V1
        for evaluation in evaluations
        for unit in _expected_units(evaluation.case)
    )
    kind_slices = {kind: _slice(evaluations, _all_cases, kind=kind) for kind in KINDS}
    meeting_slices = {
        meeting_type: _slice(
            evaluations,
            partial(_meeting_matches, meeting_type=meeting_type),
        )
        for meeting_type in protocol.meeting_type_minimums
    }
    phenomena = {phenomenon: _phenomenon(evaluations, phenomenon) for phenomenon in PHENOMENA}
    v2_entry = _v2_entry(
        corpus_cases or tuple(item.case for item in evaluations),
        protocol,
        meeting_slices,
        phenomena,
    )
    supported_recall = _rate(matched, supported)
    resolution_recall = _rate(resolved, answerable)
    false_closures = sum(report.false_question_closures for report in reports)
    return QualityReport(
        supported_recall,
        resolution_recall,
        _rate(unsupported, durable),
        false_closures,
        sum(report.capacity_misses for report in reports),
        kind_slices,
        meeting_slices,
        phenomena,
        v2_entry,
        failures(
            protocol,
            supported_recall,
            resolution_recall,
            false_closures,
            kind_slices,
            meeting_slices,
            phenomena,
        ),
        references_summary(
            tuple(unit for item in evaluations for unit in item.actual_units),
            sum(item.trimmed_references for item in evaluations),
        ),
    )


def references_summary(units: tuple[ActualUnit, ...], trimmed: int) -> dict[str, Any]:
    """변경 하나당 references 수의 분포와, 하나라도 있는 변경의 비율입니다. 게이트가 아닙니다."""
    counts = [len(unit.reference_lines) for unit in units]
    distribution: dict[str, int] = {}
    for count in counts:
        distribution[str(count)] = distribution.get(str(count), 0) + 1
    return {
        "units": len(counts),
        "unitsWithReferences": sum(1 for count in counts if count),
        "rate": (sum(1 for count in counts if count) / len(counts)) if counts else None,
        "distribution": dict(sorted(distribution.items())),
        "trimmed": trimmed,
    }


def _match(evaluation: CaseEvaluation) -> MatchReport:
    return match_units(
        _expected_units(evaluation.case),
        evaluation.actual_units,
        question_answer_sets=evaluation.case.question_answer_sets,
        raw_delta_saturated=evaluation.raw_delta_saturated,
        semantic_unit_saturated=evaluation.semantic_unit_saturated,
    )


def _all_cases(_case: AnnotatedCase) -> bool:
    return True


def _meeting_matches(case: AnnotatedCase, *, meeting_type: str) -> bool:
    return case.meeting_type == meeting_type


def _slice(
    evaluations: tuple[CaseEvaluation, ...],
    include: Callable[[AnnotatedCase], bool],
    *,
    kind: str | None = None,
) -> SliceReport:
    selected = tuple(item for item in evaluations if include(item.case))
    expected = tuple(
        unit
        for item in selected
        for unit in _expected_units(item.case)
        if unit.support is Support.SUPPORTED and (kind is None or unit.expected_kind == kind)
    )
    actual = tuple(
        unit for item in selected for unit in item.actual_units if kind is None or unit.kind == kind
    )
    matched = sum(
        match_units(
            tuple(
                unit
                for unit in _expected_units(item.case)
                if unit.support is Support.SUPPORTED
                and (kind is None or unit.expected_kind == kind)
            ),
            tuple(unit for unit in item.actual_units if kind is None or unit.kind == kind),
        ).matched_supported_units
        for item in selected
    )
    sessions = len({item.case.identity.corpus_meeting_key for item in selected})
    return SliceReport(
        len(expected),
        len(actual),
        matched,
        sessions,
        _rate(matched, len(actual)),
        _rate(matched, len(expected)),
    )


def _phenomenon(evaluations: tuple[CaseEvaluation, ...], phenomenon: str) -> PhenomenonReport:
    positives = 0
    wrong = 0
    meeting_types: set[str] = set()
    for item in evaluations:
        selected = tuple(
            unit
            for unit in _expected_units(item.case)
            if unit.support is Support.UNSUPPORTED_V1 and unit.phenomenon == phenomenon
        )
        if not selected:
            continue
        positives += len(selected)
        meeting_types.add(item.case.meeting_type)
        supported = tuple(
            unit for unit in _expected_units(item.case) if unit.support is Support.SUPPORTED
        )
        wrong += match_units((*supported, *selected), item.actual_units).wrong_kind_absorptions
    return PhenomenonReport(positives, len(meeting_types), wrong, _rate(wrong, positives))


def _rate(numerator: int, denominator: int) -> Score:
    if denominator == 0:
        return SampleStatus.INSUFFICIENT_SAMPLE
    return numerator / denominator


def _expected_units(case: AnnotatedCase) -> tuple[ExpectedUnit, ...]:
    units = {unit.unit_id: unit for unit in case.expected_units}
    for question in case.question_answer_sets:
        for unit in question.required_results:
            units.setdefault(unit.unit_id, unit)
    return tuple(units.values())


def _v2_entry(
    cases: tuple[AnnotatedCase, ...],
    protocol: AnnotationProtocol,
    meetings: dict[str, SliceReport],
    phenomena: dict[str, PhenomenonReport],
) -> V2EntryReport:
    overall = _prevalence(cases)
    by_type = {
        meeting_type: _prevalence(
            tuple(case for case in cases if case.meeting_type == meeting_type)
        )
        for meeting_type in protocol.meeting_type_minimums
    }
    high_omission_rate = _high_omission_meeting_rate(cases)
    scores = (overall, high_omission_rate, *by_type.values())
    if not _annotation_ready(protocol, meetings, phenomena) or not all(
        isinstance(score, float) for score in scores
    ):
        eligible: bool | SampleStatus = SampleStatus.INSUFFICIENT_SAMPLE
    else:
        eligible = (
            _at_least(overall, 0.05)
            or any(_at_least(score, 0.10) for score in by_type.values())
            or _at_least(high_omission_rate, 0.10)
        )
    return V2EntryReport(overall, by_type, high_omission_rate, eligible)


def _prevalence(cases: tuple[AnnotatedCase, ...]) -> Score:
    units = tuple(unit for case in cases for unit in _expected_units(case))
    durable = tuple(unit for unit in units if unit.support is not Support.NON_DURABLE)
    unsupported = sum(unit.support is Support.UNSUPPORTED_V1 for unit in durable)
    return _rate(unsupported, len(durable))


def _high_omission_meeting_rate(cases: tuple[AnnotatedCase, ...]) -> Score:
    omissions: dict[str, int] = {}
    for case in cases:
        meeting_key = case.identity.corpus_meeting_key
        omissions.setdefault(meeting_key, 0)
        omissions[meeting_key] += sum(
            unit.support is Support.UNSUPPORTED_V1 and unit.impact == "HIGH"
            for unit in _expected_units(case)
        )
    return _rate(sum(count >= 2 for count in omissions.values()), len(omissions))


def _annotation_ready(
    protocol: AnnotationProtocol,
    meetings: dict[str, SliceReport],
    phenomena: dict[str, PhenomenonReport],
) -> bool:
    return (
        protocol.durability_alpha >= 0.80
        and protocol.target_relation_alpha >= 0.75
        and protocol.outcome_alpha >= 0.75
        and all(protocol.phenomenon_alpha[item] >= 0.70 for item in PHENOMENA)
        and all(protocol.meeting_type_sessions[item] >= MIN_MEETING_SESSIONS for item in meetings)
        and all(
            protocol.phenomenon_positives[item] >= MIN_PHENOMENON_POSITIVES
            and protocol.phenomenon_meeting_types[item] >= MIN_PHENOMENON_MEETING_TYPES
            for item in phenomena
        )
    )


def _at_least(score: Score, floor: float) -> bool:
    return isinstance(score, float) and score >= floor
