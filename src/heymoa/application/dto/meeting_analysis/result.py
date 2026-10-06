from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDto
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    MeetingProjectRelationDto,
    TaskChangeDto,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment

__all__ = [
    "AnalysisRegion",
    "ContextAdditionDto",
    "EVALUATION_RETIRED",
    "MeetingRelationDto",
    "RegionFailureDto",
    "RegionResult",
    "RegionSuccessDto",
    "RelationResultDto",
]


# 영역별 결과와 그 구성 값입니다. 원본 명제의 내용·상태를 갱신하는 필드는 두지 않습니다.
class AnalysisRegion(StrEnum):
    RELATIONS = "RELATIONS"
    EVALUATION = "EVALUATION"
    """더 만들지 않는 영역입니다. 옛 요청에 실려 오면 `EVALUATION_RETIRED` 로 닫습니다."""
    SUMMARY = "SUMMARY"


@dataclass(frozen=True, slots=True)
class MeetingRelationDto:
    """회의 명제 사이 관계 하나입니다. 출발이 자식, 도착이 부모입니다.

    `label`·`definition_version` 은 만들 때의 정의를 고정해, 보관·전달에서 현재 정의로 다시 해석하지
    않게 합니다.
    """

    source: ProposalReferenceDto
    target: ProposalReferenceDto
    kind: MeetingRelationKind
    judgment: RelationJudgment
    reason: str
    citations: tuple[Tsid, ...]
    label: str
    definition_version: int

    def __post_init__(self) -> None:
        if self.source.id == self.target.id or not self.reason.strip():
            raise ValueError("관계에는 서로 다른 끝점과 이유가 필요합니다")
        if type(self.source) is not type(self.target):
            raise ValueError("회의 관계는 같은 종류의 끝점을 참조해야 합니다")
        if self.judgment is RelationJudgment.PROPOSED and not self.citations:
            raise ValueError("관계 제안에는 실제 전사 근거가 필요합니다")
        if not self.label.strip() or self.definition_version < 1:
            raise ValueError("관계에는 정의의 이름과 버전이 필요합니다")


@dataclass(frozen=True, slots=True)
class ContextAdditionDto:
    proposal: ProposalReferenceDto
    explanation: str
    citations: tuple[Tsid, ...]
    judgment: RelationJudgment

    def __post_init__(self) -> None:
        if not self.explanation.strip():
            raise ValueError("맥락 설명이 비었습니다")
        if self.judgment is RelationJudgment.PROPOSED and not self.citations:
            raise ValueError("맥락 설명에는 실제 전사 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class RelationResultDto:
    contexts: tuple[ContextAdditionDto, ...]
    relations: tuple[MeetingRelationDto, ...]
    assignments: tuple[AssignmentDto, ...] = ()
    """현재 할 일 명제마다 담당·기한 하나입니다. 할 일이 없는 회의는 비어 있습니다."""
    project_relations: tuple[MeetingProjectRelationDto, ...] = ()
    """이번 회의 명제 → 요청 승인 버전의 현재 지식 노드·할 일 관계입니다."""
    task_changes: tuple[TaskChangeDto, ...] = ()
    """기존 할 일의 변경 제안입니다. 검토 표시용이고 사람이 반영합니다."""


@dataclass(frozen=True, slots=True)
class RegionSuccessDto[T]:
    version: Tsid
    result: T


@dataclass(frozen=True, slots=True)
class RegionFailureDto:
    code: str
    detail: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.detail.strip():
            raise ValueError("영역 실패에는 오류 코드와 설명이 필요합니다")


EVALUATION_RETIRED = RegionFailureDto("REGION_RETIRED", "회의 평가는 더 이상 만들지 않습니다.")
"""옛 요청과 옛 보관본의 EVALUATION 을 닫는 실패입니다. 모델을 부르지 않습니다."""

type RegionResult = RelationResultDto | SummaryResultDto
"""영역 하나가 성공했을 때의 결과입니다. 영역과 결과 종류의 짝은 보관이 확인합니다."""
