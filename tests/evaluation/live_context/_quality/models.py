from dataclasses import dataclass

from tests.evaluation.live_context.cases import AnnotatedCase
from tests.evaluation.live_context.matching import ActualUnit, SampleStatus, Score


class QualityGateError(AssertionError):
    pass


@dataclass(frozen=True, slots=True)
class CaseEvaluation:
    case: AnnotatedCase
    actual_units: tuple[ActualUnit, ...]
    raw_delta_saturated: bool
    semantic_unit_saturated: bool
    trimmed_references: int = 0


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
class V2EntryReport:
    overall_prevalence: Score
    meeting_type_prevalence: dict[str, Score]
    high_omission_meeting_rate: Score
    eligible: bool | SampleStatus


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
    v2_entry: V2EntryReport
    failures: tuple[str, ...]
    references: dict[str, object] | None = None
    """references 비율·분포·잘린 수입니다. 회차끼리 비교하는 숫자이고 게이트가 아닙니다."""
