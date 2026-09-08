from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.result import (
    EvaluationResult,
    MeetingRelation,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.review import AnalysisReference, ReviewItem
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import CloseReason

__all__ = ["resolve_citations", "resolve_proposal", "validate_evaluation", "validate_relations"]


def resolve_proposal(inputs: MeetingInput, number: int, revision: int) -> AnalysisReference:
    if not 1 <= number <= len(inputs.analysis_items):
        raise ValueError("명제 번호가 모델 입력에 없습니다")
    reference = inputs.analysis_items[number - 1].reference
    if reference.revision != revision:
        raise ValueError("명제 revision이 모델 입력과 다릅니다")
    return reference


def resolve_citations(inputs: MeetingInput, numbers: tuple[int, ...]) -> tuple[Tsid, ...]:
    if any(not 1 <= number <= len(inputs.utterances) for number in numbers):
        raise ValueError("근거 번호가 모델 입력에 없습니다")
    return tuple(inputs.utterances[number - 1].id for number in numbers)


def validate_relations(inputs: MeetingInput, result: RelationResult) -> RelationResult:
    proposals: dict[AnalysisReference, MeetingProposal | ReviewItem] = {
        item.reference: item for item in inputs.analysis_items
    }
    seen: dict[
        tuple[AnalysisReference, AnalysisReference, MeetingRelationKind], MeetingRelation
    ] = {}
    for relation in result.relations:
        _require_references(inputs, (relation.source, relation.target), relation.citations)
        source, target = proposals[relation.source], proposals[relation.target]
        if any(
            isinstance(item, MeetingProposal) and item.close_reason is CloseReason.RETRACTED
            for item in (source, target)
        ):
            raise ValueError("철회한 명제는 현재 관계 끝점으로 사용할 수 없습니다")
        if not relation.kind.accepts(source.kind, target.kind):
            raise ValueError("관계 방향과 명제 유형이 맞지 않습니다")
        key = (relation.source, relation.target, relation.kind)
        if key in seen and seen[key] != relation:
            raise ValueError("동일 관계의 판단·근거가 충돌합니다")
        seen[key] = relation
    for context in result.contexts:
        _require_references(inputs, (context.proposal,), context.citations)
    return RelationResult(result.contexts, tuple(seen.values()))


def validate_evaluation(inputs: MeetingInput, result: EvaluationResult) -> EvaluationResult:
    for observation in result.observations:
        _require_references(inputs, observation.proposals, observation.citations)
    return result


def _require_references(
    inputs: MeetingInput, references: tuple[AnalysisReference, ...], citations: tuple[Tsid, ...]
) -> None:
    if not set(references) <= {item.reference for item in inputs.analysis_items}:
        raise ValueError("결과 명제 참조·revision이 입력에 없습니다")
    if not set(citations) <= {item.id for item in inputs.utterances}:
        raise ValueError("결과 전사 근거가 입력에 없습니다")
