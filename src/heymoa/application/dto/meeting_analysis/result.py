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
    "EvaluationAxis",
    "EvaluationDraftsDto",
    "EvaluationObservationDto",
    "EvaluationResultDto",
    "MeetingRelationDto",
    "MeetingResultDto",
    "ObservationDraftDto",
    "RegionFailureDto",
    "RegionResult",
    "RegionSuccessDto",
    "RelationResultDto",
]


# 영역별 결과와 그 구성 값입니다. 원본 명제의 내용·상태를 갱신하는 필드는 두지 않습니다.
class AnalysisRegion(StrEnum):
    RELATIONS = "RELATIONS"
    EVALUATION = "EVALUATION"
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


class EvaluationAxis(StrEnum):
    DECISION_CLARITY = "DECISION_CLARITY"
    ACTION_SPECIFICITY = "ACTION_SPECIFICITY"
    REMAINING_QUESTIONS = "REMAINING_QUESTIONS"


@dataclass(frozen=True, slots=True)
class EvaluationObservationDto:
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: tuple[ProposalReferenceDto, ...]
    citations: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.observation.strip() or not self.suggestion.strip():
            raise ValueError("평가에는 관찰과 개선 제안이 필요합니다")
        if not self.proposals and not self.citations:
            raise ValueError("평가 관찰에는 원본 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class ObservationDraftDto:
    """모델이 낸 평가 관찰 하나를 라벨·번호 그대로 옮긴 것입니다. 해석은 `screen_evaluation` 이 합니다."""

    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: tuple[str, ...]
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class EvaluationDraftsDto:
    observations: tuple[ObservationDraftDto, ...]
    scope: str
    criteria: str
    unavailable_reason: str | None
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 관찰 수입니다."""


@dataclass(frozen=True, slots=True)
class EvaluationResultDto:
    observations: tuple[EvaluationObservationDto, ...]
    scope: str
    criteria: str
    unavailable_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.scope.strip() or not self.criteria.strip():
            raise ValueError("평가 범위와 생성 기준이 필요합니다")
        if self.unavailable_reason is not None:
            if self.observations or not self.unavailable_reason.strip():
                raise ValueError("평가 불가는 관찰 대신 이유를 남겨야 합니다")
        elif not self.observations:
            raise ValueError("평가 근거가 없으면 평가 불가 사유가 필요합니다")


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


type RegionResult = RelationResultDto | EvaluationResultDto | SummaryResultDto
"""영역 하나가 성공했을 때의 결과입니다. 영역과 결과 종류의 짝은 보관이 확인합니다."""


@dataclass(frozen=True, slots=True)
class MeetingResultDto:
    """요청한 모든 영역이 종결된 결과입니다. None은 미요청 영역에만 허용합니다."""

    requested: frozenset[AnalysisRegion]
    relations: RegionSuccessDto[RelationResultDto] | RegionFailureDto | None
    evaluation: RegionSuccessDto[EvaluationResultDto] | RegionFailureDto | None
    summary: RegionSuccessDto[SummaryResultDto] | RegionFailureDto | None

    def __post_init__(self) -> None:
        if not self.requested:
            raise ValueError("요청 영역이 비었습니다")
        for region, result in (
            (AnalysisRegion.RELATIONS, self.relations),
            (AnalysisRegion.EVALUATION, self.evaluation),
            (AnalysisRegion.SUMMARY, self.summary),
        ):
            if (region in self.requested) != (result is not None):
                raise ValueError("요청 영역과 종결 결과가 일치하지 않습니다")
