from typing import cast

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus
from tests.evaluation.live_context.cases import (
    AnnotatedCase,
    AnnotationProtocol,
    CaseIdentity,
    Split,
)
from tests.evaluation.live_context.matching import (
    ActualUnit,
    ExpectedUnit,
    QuestionAnswerSet,
    Support,
)
from tests.evaluation.live_context.quality import CaseEvaluation

NOTE = parse_tsid("0000000000001")
CANDIDATE = parse_tsid("0000000000002")
SEGMENT = parse_tsid("0000000000003")


def evaluation(
    meeting_index: int,
    meeting_type: str,
    *,
    emitted: bool = True,
    saturated: bool = False,
) -> CaseEvaluation:
    supported = tuple(
        ExpectedUnit(
            unit_id=f"supported-{meeting_index}-{kind}",
            support=Support.SUPPORTED,
            evidence_lines=frozenset({index}),
            expected_operation="CREATE",
            expected_kind=kind,
            content_any=((kind,),),
        )
        for index, kind in enumerate(kinds(), start=1)
    )
    answer = ExpectedUnit(
        unit_id=f"answer-{meeting_index}",
        support=Support.SUPPORTED,
        evidence_lines=frozenset({8}),
        expected_operation="RESOLVE",
        expected_kind="ISSUE",
        expected_target_ordinal=1,
        content_any=(("해결",),),
    )
    unsupported = tuple(
        ExpectedUnit(
            unit_id=f"unsupported-{meeting_index}-{index}",
            support=Support.UNSUPPORTED_V1,
            evidence_lines=frozenset({2 + index}),
            forbidden_kinds=frozenset({"DECISION"}),
            phenomenon=phenomenon,
        )
        for index, phenomenon in enumerate(phenomena())
    )
    case = AnnotatedCase(
        case_id=f"case-{meeting_index}-{meeting_type}",
        identity=CaseIdentity(f"M{meeting_index:04d}-{meeting_type}", Split.TEST),
        meeting_type=meeting_type,
        snapshot=cast(ClassificationSnapshot, None),
        expected_units=(*supported, answer, *unsupported),
        question_answer_sets=(QuestionAnswerSet(1, (answer,)),),
    )
    actual = () if not emitted else perfect_actual()
    return CaseEvaluation(case, actual, saturated, False)


def perfect_actual() -> tuple[ActualUnit, ...]:
    created = tuple(
        ActualUnit("CREATE", kind, frozenset({index}), kind)
        for index, kind in enumerate(kinds(), start=1)
    )
    return (*created, ActualUnit("RESOLVE", "ISSUE", frozenset({8}), "해결", 1))


def protocol(*, minimum: int) -> AnnotationProtocol:
    return AnnotationProtocol(
        durability_alpha=0.9,
        phenomenon_alpha=dict.fromkeys(phenomena(), 0.8),
        target_relation_alpha=0.8,
        outcome_alpha=0.8,
        kind_minimums=dict.fromkeys(kinds(), minimum),
        meeting_type_minimums=dict.fromkeys(meeting_types(), minimum),
        meeting_type_sessions=dict.fromkeys(meeting_types(), 10),
        phenomenon_positives=dict.fromkeys(phenomena(), 30),
        phenomenon_meeting_types=dict.fromkeys(phenomena(), 3),
    )


def result(deltas: tuple[object, ...]) -> ClassificationResult:
    return ClassificationResult(
        raw_delta_count=len(deltas),
        deltas=deltas,  # type: ignore[arg-type]
        drops=(),
        line_map=(),
        shortlist=(),
        partial_invalid=False,
        semantic_unit_count=len(deltas),
        raw_delta_saturated=False,
        semantic_unit_saturated=False,
        model_version="gpt-5.6-luna/low",
        prompt_version="sha256:" + "3" * 64,
        tokenizer_version="tiktoken:0.13.0:o200k_base",
        shortlist_version="v1",
    )


def candidate() -> CandidateHead:
    return CandidateHead(
        CANDIDATE,
        1,
        1,
        CandidateKind.QUESTION,
        CandidateStatus.OPEN,
        None,
        "질문",
        1,
        1,
        0,
    )


def phenomena() -> tuple[str, ...]:
    return ("PROPOSAL", "RISK", "ASSUMPTION_HYPOTHESIS", "DISSENT", "RATIONALE")


def meeting_types() -> tuple[str, ...]:
    return (
        "BRAINSTORMING",
        "NEGOTIATION",
        "RETROSPECTIVE",
        "INTERVIEW",
        "PLANNING_STATUS",
        "OPERATIONS_INCIDENT",
    )


def kinds() -> tuple[str, ...]:
    return tuple(kind.value for kind in CandidateKind)
