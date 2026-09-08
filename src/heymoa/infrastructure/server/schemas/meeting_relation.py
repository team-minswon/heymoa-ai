"""새 회의 관계의 공통 전달 초안입니다. 기존 callback에는 연결하지 않습니다."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.application.dto.meeting_analysis.review import AnalysisReference, ReviewReference
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["MeetingRelationBody", "RelationReferenceBody", "ReviewReferenceBody"]


class RelationReferenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


class ReviewReferenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    type: Literal["REVIEW"]
    item_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


class MeetingRelationBody(ServerBody):
    source: RelationReferenceBody | ReviewReferenceBody
    target: RelationReferenceBody | ReviewReferenceBody
    # 종류의 의미는 AI가 소유합니다. 소비자는 미등록 이름도 같은 형식으로 보존합니다.
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]
    definition_version: Annotated[int, Field(strict=True, gt=0)]
    label: Annotated[str, Field(min_length=1)]
    judgment: RelationJudgment
    reason: Annotated[str, Field(min_length=1)]
    citations: list[TsidWire]

    @classmethod
    def of(cls, relation: MeetingRelation) -> "MeetingRelationBody":
        return cls(
            source=_reference(relation.source),
            target=_reference(relation.target),
            kind=relation.kind.value,
            definition_version=relation.definition_version,
            label=relation.label,
            judgment=relation.judgment,
            reason=relation.reason,
            citations=[str(item) for item in relation.citations],
        )


def _reference(reference: AnalysisReference) -> RelationReferenceBody | ReviewReferenceBody:
    if isinstance(reference, ReviewReference):
        return ReviewReferenceBody(
            type="REVIEW", item_id=str(reference.id), revision=reference.revision
        )
    return RelationReferenceBody(proposal_id=str(reference.id), revision=reference.revision)
