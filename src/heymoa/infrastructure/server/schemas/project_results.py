from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictBool, StrictStr, field_validator
from pydantic.json_schema import SkipJsonSchema

from heymoa.application.dto.project_analysis.input import TaskStatus
from heymoa.application.dto.project_analysis.summary import SummarySection
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_relation import ReviewReferenceBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = [
    "ApprovedReferenceBody",
    "ProjectComparisonBody",
    "ProjectLinksBody",
    "ProjectSummaryBody",
]


class _ProjectValueBody(ServerBody):
    model_config = ConfigDict(extra="forbid")


class ApprovedReferenceBody(_ProjectValueBody):
    type: Literal["APPROVED"]
    item_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


class _ReviewSupportBody(_ProjectValueBody):
    item: ReviewReferenceBody
    citations: list[TsidWire] = Field(min_length=1)


class _ApprovedUpdateBody(_ProjectValueBody):
    target: ApprovedReferenceBody
    support: list[_ReviewSupportBody] = Field(min_length=1)
    # 미변경 필드는 제공하지 않으며 전송 시 exclude_unset으로 생략합니다.
    content: Annotated[StrictStr, Field(min_length=1)] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None
    )
    current: StrictBool | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    task_status: TaskStatus | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    assignee_text: Annotated[StrictStr, Field(min_length=1)] | None = None
    due_text: Annotated[StrictStr, Field(min_length=1)] | None = None

    @field_validator("content", "current", "task_status")
    @classmethod
    def _reject_clear(cls, value: object) -> object:
        if value is None:
            raise ValueError("내용·현재성·업무 상태는 null로 해제할 수 없습니다")
        return value


class _NewApprovalBody(_ProjectValueBody):
    source: _ReviewSupportBody
    assignee_text: Annotated[StrictStr, Field(min_length=1)] | None = None
    due_text: Annotated[StrictStr, Field(min_length=1)] | None = None


class _ProjectRelationBody(_ProjectValueBody):
    source: ReviewReferenceBody
    target: ApprovedReferenceBody
    kind: Annotated[StrictStr, Field(min_length=1)]
    label: Annotated[StrictStr, Field(min_length=1)]
    definition_version: Annotated[int, Field(strict=True, gt=0)]
    judgment: RelationJudgment
    reason: Annotated[StrictStr, Field(min_length=1)]
    conditions: StrictStr | None
    citations: list[TsidWire]
    approved_evidence: list[TsidWire]


class _UnresolvedBody(_ProjectValueBody):
    item: ReviewReferenceBody
    reason: Annotated[StrictStr, Field(min_length=1)]


class ProjectComparisonBody(_ProjectValueBody):
    relations: list[_ProjectRelationBody]
    updates: list[_ApprovedUpdateBody]
    additions: list[_NewApprovalBody]
    limitations: list[str]
    unresolved: list[_UnresolvedBody]


class _DescriptionSourceBody(_ProjectValueBody):
    type: Literal["DESCRIPTION"]
    revision: Annotated[int, Field(strict=True, ge=0)]


class _ApprovedSourceBody(_ProjectValueBody):
    type: Literal["APPROVED"]
    item: ApprovedReferenceBody
    evidence: list[TsidWire] = Field(min_length=1)


class _SummaryStatementBody(_ProjectValueBody):
    section: SummarySection
    title: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    sources: list[_DescriptionSourceBody | _ApprovedSourceBody] = Field(min_length=1)


class ProjectSummaryBody(_ProjectValueBody):
    statements: list[_SummaryStatementBody]
    criteria: str = Field(min_length=1)
    unavailable_reason: str | None


class _ProjectBasisBody(_ProjectValueBody):
    project_id: TsidWire
    items: list[ApprovedReferenceBody] = Field(min_length=1)


class _ProjectLinkBody(_ProjectValueBody):
    source: _ProjectBasisBody
    target: _ProjectBasisBody
    # 승인 관계와 같이 열린 문자열입니다. enum 으로 두면 어휘가 바뀐 뒤 옛 결과를 재전달할 수 없습니다.
    kind: Annotated[StrictStr, Field(min_length=1)]
    label: Annotated[StrictStr, Field(min_length=1)]
    definition_version: Annotated[int, Field(strict=True, gt=0)]
    judgment: RelationJudgment
    reason: Annotated[StrictStr, Field(min_length=1)]
    conditions: StrictStr | None


class _NextProjectBody(_ProjectValueBody):
    proposal_id: Annotated[StrictStr, Field(min_length=1)]
    title: Annotated[StrictStr, Field(min_length=1)]
    purpose: Annotated[StrictStr, Field(min_length=1)]
    scope: Annotated[StrictStr, Field(min_length=1)]
    reason: Annotated[StrictStr, Field(min_length=1)]
    basis: list[_ProjectBasisBody] = Field(min_length=1)


class ProjectLinksBody(_ProjectValueBody):
    """프로젝트 간 연결 제안입니다. APP-563 저장 계약과 이름을 대조하기 전의 가정 wire 입니다."""

    links: list[_ProjectLinkBody]
    proposals: list[_NextProjectBody]
    limitations: list[str]
