from datetime import date
from typing import Annotated, Literal

from pydantic import ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_relation import RelationReferenceBody
from heymoa.infrastructure.server.schemas.project_results import ApprovedReferenceBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = [
    "MeetingItemEnrichmentBody",
    "MeetingRelationsBody",
    "MeetingSummaryBody",
]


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
    due: date | None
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


class MeetingItemEnrichmentBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    assignments: list[_AssignmentBody]


class _MeetingProposalTargetBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    note_id: TsidWire
    proposal_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


type _MeetingLinkTargetBody = _MeetingProposalTargetBody | ApprovedReferenceBody


class _MeetingLinkBody(ServerBody):
    """옛 보관분의 관계도 현재 enum으로 다시 판정하지 않고 옮깁니다."""

    model_config = ConfigDict(extra="forbid")
    source: RelationReferenceBody
    target: _MeetingLinkTargetBody
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]
    evidence_sequences: list[int]
    reason: str = Field(min_length=1)


class _MeetingConflictBody(_MeetingLinkBody):
    kind: Literal["CONFLICTS_WITH", "SUPERSEDES", "CANCELS", "RESOLVES"]


class _AgendaLinkSourceBody(ServerBody):
    """이번 노트 안건 id 나 같은 요청 sections 의 ref 중 하나입니다."""

    model_config = ConfigDict(extra="forbid")
    agenda_id: TsidWire | None = None
    ref: str | None = None


class _AgendaLinkTargetBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    note_id: TsidWire
    agenda_id: TsidWire | None = None
    ref: str | None = Field(default=None, max_length=100)


class _AgendaLinkBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    source: _AgendaLinkSourceBody
    target: _AgendaLinkTargetBody


class MeetingRelationsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    project_relations: list[_ProjectRelationBody]
    task_changes: list[_TaskChangeBody]
    meeting_links: list[_MeetingLinkBody] = []
    agenda_links: list[_AgendaLinkBody] = []
    conflicts: list[_MeetingConflictBody] = Field(default_factory=list, exclude_if=lambda v: not v)


class _SummarySentenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    proposals: list[RelationReferenceBody] = Field(min_length=1)


class _SummarySectionBody(ServerBody):
    """안건 하나입니다. 이어 쓰는 안건은 `agenda_id`, 새 안건은 요청 안 임시 참조 `ref` 를 싣습니다(APP-1054)."""

    model_config = ConfigDict(extra="forbid")
    agenda_id: str | None = None
    ref: str | None = Field(default=None, max_length=100)
    title: str = Field(min_length=1, max_length=1000)
    completed: bool
    proposal_ids: list[str]
    description: list[_SummarySentenceBody]
    conclusions: list[_SummarySentenceBody]
    summary: str | None = Field(default=None, max_length=1000, exclude_if=lambda v: v is None)
    """안건 한 줄 요약입니다(APP-1074). 비었으면 칸을 빼 이 칸을 모르는 server 도 받습니다."""
    open_items: list[_SummarySentenceBody]


class MeetingSummaryBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    as_of_sequence: int | None = None
    """이 안건 확정이 반영한 마지막 발화 sequence 입니다."""
    headline: str | None
    decisions: list[_SummarySentenceBody]
    sections: list[_SummarySectionBody]
    abstract: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)
    agenda_links: list[_AgendaLinkBody] = Field(default_factory=list, exclude_if=lambda v: not v)
