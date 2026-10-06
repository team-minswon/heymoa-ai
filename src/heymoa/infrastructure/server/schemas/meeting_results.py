from datetime import date
from typing import Annotated, Literal

from pydantic import ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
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


class _SummarySentenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    proposals: list[RelationReferenceBody] = Field(min_length=1)


class _SummarySectionBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    ordinal: Annotated[int, Field(strict=True, gt=0)]
    title: str = Field(min_length=1)
    agenda: RelationReferenceBody | None
    members: list[RelationReferenceBody]
    description: list[_SummarySentenceBody]
    conclusions: list[_SummarySentenceBody]
    open_items: list[_SummarySentenceBody]


class MeetingSummaryBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    headline: str | None
    decisions: list[_SummarySentenceBody]
    sections: list[_SummarySectionBody]
