from datetime import date
from typing import Annotated, Literal

from pydantic import ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.dto.meeting_analysis.result import EvaluationAxis
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_relation import (
    MeetingRelationBody,
    RelationReferenceBody,
)
from heymoa.infrastructure.server.schemas.project_results import ApprovedReferenceBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = [
    "MeetingRelationsBody",
    "MeetingEvaluationBody",
    "MeetingSummaryBody",
]


class _ContextAdditionBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    explanation: str = Field(min_length=1)
    citations: list[TsidWire]
    judgment: RelationJudgment


class _SpeakerAssigneeBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    type: Literal["SPEAKER"]
    speaker_id: str = Field(min_length=1)


class _ParticipantAssigneeBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    type: Literal["PARTICIPANT"]
    participant_type: ParticipantKind
    id: TsidWire


type _Assignee = _SpeakerAssigneeBody | _ParticipantAssigneeBody


class _AssignmentBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    assignee: _Assignee | None
    assignee_candidates: list[_Assignee]
    due: date | None
    due_candidates: list[date]
    citations: list[TsidWire]


class _ProjectRelationBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    source: RelationReferenceBody
    target: ApprovedReferenceBody
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]
    label: str = Field(min_length=1)
    definition_version: Annotated[int, Field(strict=True, gt=0)]
    judgment: RelationJudgment
    ends_target: bool
    reason: str = Field(min_length=1)
    conditions: Annotated[str, Field(min_length=1)] | None
    citations: list[TsidWire]


class _AssigneeChangeBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    value: _Assignee | None


class _DueChangeBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    value: date | None


def _is_unchanged(value: object) -> bool:
    return value is None


class _TaskChangeBody(ServerBody):
    """적지 않은 필드는 미변경이라 보내지 않습니다. 계약에서 세 필드는 null 을 받지 않습니다."""

    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    target: ApprovedReferenceBody
    status: TaskStatus | SkipJsonSchema[None] = Field(default=None, exclude_if=_is_unchanged)
    assignee: _AssigneeChangeBody | SkipJsonSchema[None] = Field(
        default=None, exclude_if=_is_unchanged
    )
    due: _DueChangeBody | SkipJsonSchema[None] = Field(default=None, exclude_if=_is_unchanged)
    reason: str = Field(min_length=1)
    citations: list[TsidWire]


class MeetingRelationsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    contexts: list[_ContextAdditionBody]
    relations: list[MeetingRelationBody]
    assignments: list[_AssignmentBody]
    project_relations: list[_ProjectRelationBody]
    task_changes: list[_TaskChangeBody]


class _EvaluationObservationBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    axis: EvaluationAxis
    observation: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)
    proposals: list[RelationReferenceBody]
    citations: list[TsidWire]


class MeetingEvaluationBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    observations: list[_EvaluationObservationBody]
    scope: str = Field(min_length=1)
    criteria: str = Field(min_length=1)
    unavailable_reason: str | None


class _ClusterMemberBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    kind: ProposalKind
    uncertain: bool


class _RelationKeyBody(ServerBody):
    """같은 실행의 관계 결과 안에서 관계 하나를 가리키는 삼중항입니다."""

    model_config = ConfigDict(extra="forbid")
    source: RelationReferenceBody
    target: RelationReferenceBody
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]


class _ClusterSignalsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposals: Annotated[int, Field(strict=True, ge=0)]
    conclusions: Annotated[int, Field(strict=True, ge=0)]
    open: Annotated[int, Field(strict=True, ge=0)]
    agenda_sequence: int | None


class _ClusterBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    ordinal: Annotated[int, Field(strict=True, gt=0)]
    agenda: RelationReferenceBody | None
    center: RelationReferenceBody | None
    members: list[_ClusterMemberBody]
    relations: list[_RelationKeyBody]
    also: list[RelationReferenceBody]
    signals: _ClusterSignalsBody


class _ClusterSentenceBody(ServerBody):
    """헤드라인과 리드 문장입니다. 계약은 둘을 따로 이름 짓지만 모양이 같습니다."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    clusters: list[Annotated[int, Field(strict=True, gt=0)]] = Field(min_length=1)


class _DecisionSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    insights: list[RelationReferenceBody]


class _ActionSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    progress: list[RelationReferenceBody]


class _IssueSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody
    background: list[RelationReferenceBody]
    resolved_by: list[RelationReferenceBody]


class _ParagraphSlotsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    decisions: list[_DecisionSlotBody]
    actions: list[_ActionSlotBody]
    issues: list[_IssueSlotBody]
    observations: list[RelationReferenceBody]


class _SummarySentenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    proposals: list[RelationReferenceBody] = Field(min_length=1)
    relations: list[_RelationKeyBody]


class _SummaryParagraphBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    ordinal: Annotated[int, Field(strict=True, gt=0)]
    topic: str = Field(min_length=1)
    slots: _ParagraphSlotsBody
    sentences: list[_SummarySentenceBody]
    open: list[RelationReferenceBody]


class MeetingSummaryBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    clusters: list[_ClusterBody]
    headline: _ClusterSentenceBody | None
    lead: list[_ClusterSentenceBody]
    paragraphs: list[_SummaryParagraphBody]
