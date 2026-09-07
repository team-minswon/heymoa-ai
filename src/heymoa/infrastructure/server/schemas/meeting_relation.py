"""새 회의 관계의 공통 전달 초안입니다. 기존 callback에는 연결하지 않습니다."""

from typing import Annotated

from pydantic import Field

from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["MeetingRelationBody"]


class RelationReferenceBody(ServerBody):
    proposal_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


class MeetingRelationBody(ServerBody):
    source: RelationReferenceBody
    target: RelationReferenceBody
    # 종류의 의미는 AI가 소유합니다. 소비자는 미등록 이름도 같은 형식으로 보존합니다.
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]
    definition_version: Annotated[int, Field(strict=True, gt=0)]
    label: Annotated[str, Field(min_length=1)]
    judgment: RelationJudgment
    reason: Annotated[str, Field(min_length=1)]
    citations: list[TsidWire]

    @classmethod
    def of(cls, relation: MeetingRelation) -> "MeetingRelationBody":
        definition = relation.kind.definition
        return cls(
            source=RelationReferenceBody(
                proposal_id=str(relation.source.id), revision=relation.source.revision
            ),
            target=RelationReferenceBody(
                proposal_id=str(relation.target.id), revision=relation.target.revision
            ),
            kind=relation.kind.value,
            definition_version=definition.version,
            label=definition.label,
            judgment=relation.judgment,
            reason=relation.reason,
            citations=[str(item) for item in relation.citations],
        )
