from collections.abc import Callable
from functools import partial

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
    evaluations: tuple[CaseEvaluation, ...], protocol: AnnotationProtocol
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
    v2_entry = _v2_entry(evaluations, protocol, meeting_slices, phenomena)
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
    )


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
    evaluations: tuple[CaseEvaluation, ...],
    protocol: AnnotationProtocol,
    meetings: dict[str, SliceReport],
    phenomena: dict[str, PhenomenonReport],
) -> V2EntryReport:
    overall = _prevalence(evaluations)
    by_type = {
        meeting_type: _prevalence(
            tuple(item for item in evaluations if item.case.meeting_type == meeting_type)
        )
        for meeting_type in protocol.meeting_type_minimums
    }
    high_omission_rate = _high_omission_meeting_rate(evaluations)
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


def _prevalence(evaluations: tuple[CaseEvaluation, ...]) -> Score:
    units = tuple(unit for item in evaluations for unit in _expected_units(item.case))
    durable = tuple(unit for unit in units if unit.support is not Support.NON_DURABLE)
    unsupported = sum(unit.support is Support.UNSUPPORTED_V1 for unit in durable)
    return _rate(unsupported, len(durable))


def _high_omission_meeting_rate(evaluations: tuple[CaseEvaluation, ...]) -> Score:
    omissions: dict[str, int] = {}
    for item in evaluations:
        meeting_key = item.case.identity.corpus_meeting_key
        omissions.setdefault(meeting_key, 0)
        omissions[meeting_key] += sum(
            unit.support is Support.UNSUPPORTED_V1
            and unit.impact == "HIGH"
            and not _absorbed(unit, item.actual_units)
            for unit in _expected_units(item.case)
        )
    return _rate(sum(count >= 2 for count in omissions.values()), len(omissions))


def _absorbed(unit: ExpectedUnit, actual: tuple[ActualUnit, ...]) -> bool:
    return any(
        bool(unit.evidence_lines & emitted.evidence_lines)
        and (emitted.kind in unit.forbidden_kinds or emitted.operation in unit.forbidden_operations)
        for emitted in actual
    )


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
        and all(report.sessions >= MIN_MEETING_SESSIONS for report in meetings.values())
        and all(
            report.positives >= MIN_PHENOMENON_POSITIVES
            and report.meeting_types >= MIN_PHENOMENON_MEETING_TYPES
            for report in phenomena.values()
        )
    )


def _at_least(score: Score, floor: float) -> bool:
    return isinstance(score, float) and score >= floor
