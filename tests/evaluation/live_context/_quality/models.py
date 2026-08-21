from dataclasses import dataclass

from tests.evaluation.live_context.cases import AnnotatedCase
from tests.evaluation.live_context.matching import ActualUnit, Score


class QualityGateError(AssertionError):
    pass


@dataclass(frozen=True, slots=True)
class CaseEvaluation:
    case: AnnotatedCase
    actual_units: tuple[ActualUnit, ...]
    raw_delta_saturated: bool
    semantic_unit_saturated: bool


@dataclass(frozen=True, slots=True)
class SliceReport:
    samples: int
    emitted: int
    matched: int
    sessions: int
    precision: Score
    recall: Score


@dataclass(frozen=True, slots=True)
class PhenomenonReport:
    positives: int
    meeting_types: int
    wrong_kind_absorptions: int
    wrong_kind_absorption: Score


@dataclass(frozen=True, slots=True)
class QualityReport:
    supported_recall: Score
    answerable_question_resolution_recall: Score
    unsupported_prevalence: Score
    false_question_closures: int
    capacity_misses: int
    kind_slices: dict[str, SliceReport]
    meeting_type_slices: dict[str, SliceReport]
    phenomenon_slices: dict[str, PhenomenonReport]
    failures: tuple[str, ...]
