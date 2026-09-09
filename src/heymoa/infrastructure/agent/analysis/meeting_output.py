from pydantic import BaseModel, ConfigDict, Field, StrictInt

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import (
    ContextAddition,
    EvaluationAxis,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.review import AnalysisReference
from heymoa.application.services.meeting_references import resolve_citations, resolve_proposal
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.infrastructure.rendering.relations import describe_relations

__all__ = ["RelationOutput", "EvaluationOutput"]

# 구조화 출력의 모든 object는 추가 필드를 거절하고 모든 필드를 요구합니다.
STRICT = ConfigDict(extra="forbid")


class ReferenceOutput(BaseModel):
    model_config = STRICT
    number: StrictInt
    revision: StrictInt

    def to_reference(self, inputs: MeetingInput) -> AnalysisReference:
        return resolve_proposal(inputs, self.number, self.revision)


class ContextOutput(BaseModel):
    model_config = STRICT
    proposal: ReferenceOutput
    explanation: str
    citations: list[StrictInt]
    judgment: RelationJudgment


class LinkOutput(BaseModel):
    model_config = STRICT
    source: ReferenceOutput
    target: ReferenceOutput
    kind: MeetingRelationKind = Field(description=describe_relations(MeetingRelationKind))
    judgment: RelationJudgment
    reason: str
    citations: list[StrictInt]


class RelationOutput(BaseModel):
    model_config = STRICT
    contexts: list[ContextOutput]
    relations: list[LinkOutput]

    def to_result(self, inputs: MeetingInput) -> RelationResult:
        return RelationResult(
            tuple(
                ContextAddition(
                    item.proposal.to_reference(inputs),
                    item.explanation,
                    resolve_citations(inputs, tuple(item.citations)),
                    item.judgment,
                )
                for item in self.contexts
            ),
            tuple(
                MeetingRelation(
                    item.source.to_reference(inputs),
                    item.target.to_reference(inputs),
                    item.kind,
                    item.judgment,
                    item.reason,
                    resolve_citations(inputs, tuple(item.citations)),
                )
                for item in self.relations
            ),
        )


class ObservationOutput(BaseModel):
    model_config = STRICT
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: list[ReferenceOutput]
    citations: list[StrictInt]


class EvaluationOutput(BaseModel):
    model_config = STRICT
    observations: list[ObservationOutput]
    scope: str
    criteria: str
    unavailable_reason: str | None

    def to_result(self, inputs: MeetingInput) -> EvaluationResult:
        return EvaluationResult(
            tuple(
                EvaluationObservation(
                    item.axis,
                    item.observation,
                    item.suggestion,
                    tuple(ref.to_reference(inputs) for ref in item.proposals),
                    resolve_citations(inputs, tuple(item.citations)),
                )
                for item in self.observations
            ),
            self.scope,
            self.criteria,
            self.unavailable_reason,
        )
