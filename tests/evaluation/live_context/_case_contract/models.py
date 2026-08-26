from dataclasses import dataclass

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.domain.value_objects.live_context import CandidateKind
from tests.evaluation.live_context.loading import CaseIdentity
from tests.evaluation.live_context.matching import ExpectedUnit, QuestionAnswerSet

ANNOTATED_CASES_FILE = "adjudicated-cases.v1.jsonl"
ANNOTATED_MANIFEST_FILE = "adjudicated-cases.v1.manifest.json"
HUMAN_LABELS_FILE = "human-labels.v1.jsonl"
CODEX_LABELS_FILE = "codex-labels.v1.jsonl"
ANNOTATED_SCHEMA_VERSION = "app452.live-context-cases.v1"
PHENOMENA = (
    "PROPOSAL",
    "RISK",
    "ASSUMPTION_HYPOTHESIS",
    "DISSENT",
    "RATIONALE",
)
KINDS = tuple(kind.value for kind in CandidateKind)


@dataclass(frozen=True, slots=True)
class EvaluationPins:
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str


@dataclass(frozen=True, slots=True)
class AnnotationProtocol:
    durability_alpha: float
    phenomenon_alpha: dict[str, float]
    target_relation_alpha: float
    outcome_alpha: float
    kind_minimums: dict[str, int]
    meeting_type_minimums: dict[str, int]
    meeting_type_sessions: dict[str, int]
    phenomenon_positives: dict[str, int]
    phenomenon_meeting_types: dict[str, int]


@dataclass(frozen=True, slots=True)
class AnnotatedCase:
    case_id: str
    identity: CaseIdentity
    meeting_type: str
    snapshot: ClassificationSnapshot
    expected_units: tuple[ExpectedUnit, ...]
    question_answer_sets: tuple[QuestionAnswerSet, ...]


@dataclass(frozen=True, slots=True)
class AnnotatedCaseSet:
    pins: EvaluationPins
    protocol: AnnotationProtocol
    cases: tuple[AnnotatedCase, ...]
