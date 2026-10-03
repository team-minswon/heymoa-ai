"""이번 회의 명제를 프로젝트의 현재 지식 노드·할 일과 견주는 판정에 오가는 값입니다.

판정 하나의 입력·초안·결과라 함께 바뀌어 한 파일에 둡니다.
"""

from dataclasses import dataclass, field
from datetime import date

from heymoa.application.dto.assignee import MeetingAssignee
from heymoa.application.dto.meeting_analysis.assignment import AssigneeDraftDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "FieldChangeDto",
    "MeetingProjectRelationDto",
    "ProjectRelationDraftDto",
    "ProjectRelationDraftsDto",
    "ProjectRelationInputDto",
    "ProjectRelationSourceDto",
    "TaskChangeDto",
    "TaskChangeDraftDto",
]


@dataclass(frozen=True, slots=True)
class ProjectRelationSourceDto:
    """이번 회의 명제 하나와 색인이 그 명제에 고른 후보입니다."""

    proposal: ProposalReferenceDto
    candidates: tuple[ApprovedReferenceDto, ...]


@dataclass(frozen=True, slots=True)
class ProjectRelationInputDto:
    meeting: MeetingInputDto
    sources: tuple[ProjectRelationSourceDto, ...]
    targets: tuple[ApprovedItemDto, ...]
    """후보와 저장된 관계로 넓힌 이웃입니다. 모델이 보는 번호 순서입니다."""
    relations: tuple[ApprovedRelationDto, ...]
    """도착 항목끼리 이미 저장된 관계입니다. 판정의 맥락으로만 보입니다."""

    def __post_init__(self) -> None:
        references = {item.reference for item in self.targets}
        if len(references) != len(self.targets):
            raise ValueError("프로젝트 대비 도착 항목이 중복되었습니다")
        candidates = {item for source in self.sources for item in source.candidates}
        ends = {end for relation in self.relations for end in (relation.source, relation.target)}
        if not candidates | ends <= references:
            raise ValueError("후보·저장된 관계가 도착 항목 밖을 가리킵니다")

    def target_numbers(self) -> OrdinalTable[ApprovedReferenceDto]:
        """모델이 보는 프로젝트 항목 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
        return OrdinalTable(item.reference for item in self.targets)


@dataclass(frozen=True, slots=True)
class FieldChangeDto[T]:
    """적힌 필드만 바꿉니다. 필드 자리가 None 이면 미변경이고, `value` 가 None 이면 해제입니다."""

    value: T


@dataclass(frozen=True, slots=True)
class ProjectRelationDraftDto:
    """모델이 낸 관계 하나를 라벨·번호 그대로 옮긴 것입니다. 해석과 선별은 application 이 합니다."""

    kind: ProjectRelationKind
    source: str
    target: int
    judgment: RelationJudgment
    reason: str
    conditions: str | None
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class TaskChangeDraftDto:
    """모델이 기존 할 일 하나에 낸 담당·기한 변경을 라벨·번호 그대로 옮긴 것입니다."""

    source: str
    target: int
    assignee: FieldChangeDto[AssigneeDraftDto | None] | None
    due: FieldChangeDto[str | None] | None
    reason: str
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ProjectRelationDraftsDto:
    relations: tuple[ProjectRelationDraftDto, ...]
    task_changes: tuple[TaskChangeDraftDto, ...]
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 관계·할 일 변경 수입니다."""


@dataclass(frozen=True, slots=True)
class MeetingProjectRelationDto:
    """이번 회의 명제 → 프로젝트 항목 관계입니다. 라벨과 끝낼 표시는 생성 당시 종류 정의로 고정합니다."""

    source: ProposalReferenceDto
    target: ApprovedReferenceDto
    target_kind: ProposalKind
    """도착 항목의 종류입니다. 끝낼 표시를 정합니다 — 도착이 할 일이면 옛 노드를 끝내지 않습니다."""
    kind: ProjectRelationKind
    judgment: RelationJudgment
    reason: str
    conditions: str | None
    citations: tuple[Tsid, ...]
    label: str = field(init=False)
    definition_version: int = field(init=False)
    ends_target: bool = field(init=False)

    def __post_init__(self) -> None:
        definition = self.kind.definition
        object.__setattr__(self, "label", definition.label)
        object.__setattr__(self, "definition_version", definition.version)
        object.__setattr__(self, "ends_target", self.kind.is_ending(self.target_kind))
        if not self.reason.strip():
            raise ValueError("프로젝트 관계에는 이유가 필요합니다")
        if self.conditions is not None and not self.conditions.strip():
            raise ValueError("적용 조건은 빈 문자열 대신 없음으로 둡니다")
        if self.judgment is RelationJudgment.PROPOSED and not self.citations:
            raise ValueError("관계 제안에는 실제 전사 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class TaskChangeDto:
    """기존 할 일 하나의 변경 제안입니다. 상태는 완료·취소 관계에서 코드가 붙이고 담당·기한은 모델이 냅니다."""

    proposal: ProposalReferenceDto
    target: ApprovedReferenceDto
    status: TaskStatus | None
    assignee: FieldChangeDto[MeetingAssignee | None] | None
    due: FieldChangeDto[date | None] | None
    reason: str
    citations: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("할 일 변경 제안에는 이유가 필요합니다")
        if self.status is None and self.assignee is None and self.due is None:
            raise ValueError("바꿀 것이 없는 할 일 변경 제안입니다")
