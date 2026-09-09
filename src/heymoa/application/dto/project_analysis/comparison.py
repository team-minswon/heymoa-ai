from dataclasses import dataclass, field

from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_analysis.input import ApprovedReference, TaskStatus
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind

__all__ = [
    "ReviewSupport",
    "ContentChange",
    "TextChange",
    "ApprovedUpdate",
    "NewApproval",
    "ProjectRelation",
    "ProjectComparison",
    "UnresolvedReview",
]


@dataclass(frozen=True, slots=True)
class ReviewSupport:
    item: ReviewReference
    citations: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.citations or len(self.citations) != len(set(self.citations)):
            raise ValueError("변경 효과에는 중복 없는 실제 전사 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class ContentChange:
    value: str

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("승인 내용은 빈 값으로 해제할 수 없습니다")


@dataclass(frozen=True, slots=True)
class TextChange:
    """값 객체가 없으면 미변경이고, value=None은 명시적인 해제입니다."""

    value: str | None

    def __post_init__(self) -> None:
        if self.value is not None and not self.value.strip():
            raise ValueError("담당·기한은 빈 문자열 대신 명시적 해제를 사용해야 합니다")


@dataclass(frozen=True, slots=True)
class ApprovedUpdate:
    target: ApprovedReference
    support: tuple[ReviewSupport, ...]
    content: ContentChange | None = None
    current: bool | None = None
    task_status: TaskStatus | None = None
    assignee: TextChange | None = None
    due: TextChange | None = None

    def __post_init__(self) -> None:
        if not self.support:
            raise ValueError("기존 승인항목의 변경·근거 추가에는 출처가 필요합니다")

    @property
    def evidence_only(self) -> bool:
        return all(
            value is None
            for value in (self.content, self.current, self.task_status, self.assignee, self.due)
        )


@dataclass(frozen=True, slots=True)
class NewApproval:
    source: ReviewSupport
    assignee: TextChange | None = None
    due: TextChange | None = None


@dataclass(frozen=True, slots=True)
class ProjectRelation:
    source: ReviewReference
    target: ApprovedReference
    kind: ProjectRelationKind
    judgment: RelationJudgment
    reason: str
    conditions: str | None
    citations: tuple[Tsid, ...]
    approved_evidence: tuple[Tsid, ...]
    label: str = field(init=False)
    definition_version: int = field(init=False)

    def __post_init__(self) -> None:
        definition = self.kind.definition
        object.__setattr__(self, "label", definition.label)
        object.__setattr__(self, "definition_version", definition.version)
        if not self.reason.strip():
            raise ValueError("프로젝트 관계의 이유가 필요합니다")
        if self.conditions is not None and not self.conditions.strip():
            raise ValueError("적용 조건은 빈 문자열 대신 미지정을 구분해야 합니다")
        if self.judgment is RelationJudgment.PROPOSED and (
            not self.citations or not self.approved_evidence
        ):
            raise ValueError("관계 제안에는 검토본과 승인본 양쪽 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class UnresolvedReview:
    item: ReviewReference
    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("검토 항목을 판정하지 못한 이유가 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectComparison:
    relations: tuple[ProjectRelation, ...]
    updates: tuple[ApprovedUpdate, ...]
    additions: tuple[NewApproval, ...]
    limitations: tuple[str, ...] = ()
    unresolved: tuple[UnresolvedReview, ...] = ()

    def __post_init__(self) -> None:
        updated = [item.target.id for item in self.updates]
        added = [item.source.item.id for item in self.additions]
        if len(updated) != len(set(updated)) or len(added) != len(set(added)):
            raise ValueError("한 항목의 승인 효과를 여러 번 제안할 수 없습니다")
        supporting = {
            source.item.id
            for item in self.updates
            if item.current is not False
            or any(
                value is not None
                for value in (item.content, item.task_status, item.assignee, item.due)
            )
            for source in item.support
        }
        if supporting & set(added):
            raise ValueError("동일 검토 항목을 재언급·보강과 신규 승인에 함께 사용할 수 없습니다")
        if any(not value.strip() for value in self.limitations):
            raise ValueError("판정 한계는 빈 설명일 수 없습니다")
