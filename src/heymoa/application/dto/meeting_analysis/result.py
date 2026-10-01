from dataclasses import dataclass, field
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.assignment import Assignment
from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.meeting_analysis.project_relation import (
    MeetingProjectRelation,
    TaskChange,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResult
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment

__all__ = [
    "AnalysisRegion",
    "ContextAddition",
    "ContextDraft",
    "RelationDraft",
    "RelationDrafts",
    "EvaluationAxis",
    "EvaluationDrafts",
    "EvaluationObservation",
    "EvaluationResult",
    "MeetingRelation",
    "MeetingResult",
    "ObservationDraft",
    "RegionFailure",
    "RegionResult",
    "RegionSuccess",
    "RelationResult",
]


# 영역별 결과와 그 구성 값입니다. 원본 명제의 내용·상태를 갱신하는 필드는 두지 않습니다.
class AnalysisRegion(StrEnum):
    RELATIONS = "RELATIONS"
    EVALUATION = "EVALUATION"
    SUMMARY = "SUMMARY"


@dataclass(frozen=True, slots=True)
class MeetingRelation:
    source: ProposalReference
    target: ProposalReference
    kind: MeetingRelationKind
    judgment: RelationJudgment
    reason: str
    citations: tuple[Tsid, ...]
    label: str = field(init=False)
    definition_version: int = field(init=False)

    def __post_init__(self) -> None:
        # 생성 당시 정의를 고정해 이후 보관·전달에서 현재 정의로 다시 해석하지 않습니다.
        definition = self.kind.definition
        object.__setattr__(self, "label", definition.label)
        object.__setattr__(self, "definition_version", definition.version)
        if self.source.id == self.target.id or not self.reason.strip():
            raise ValueError("관계에는 서로 다른 끝점과 이유가 필요합니다")
        if type(self.source) is not type(self.target):
            raise ValueError("회의 관계는 같은 종류의 끝점을 참조해야 합니다")
        if self.judgment is RelationJudgment.PROPOSED and not self.citations:
            raise ValueError("관계 제안에는 실제 전사 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class RelationDraft:
    """모델이 낸 관계 하나를 라벨 그대로 옮긴 것입니다. 해석과 선별은 application 이 합니다.

    어댑터는 이름만 옮기므로 표 밖 라벨·없는 근거 번호도 여기까지는 옵니다. 그것을 관계 하나의
    문제로 가르는 것이 `screen_relations` 입니다 — 어댑터가 해석하면 하나가 틀릴 때 영역이 죽습니다.
    """

    kind: MeetingRelationKind
    source: str
    target: str
    judgment: RelationJudgment
    reason: str
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ContextDraft:
    proposal: str
    explanation: str
    citations: tuple[int, ...]
    judgment: RelationJudgment


@dataclass(frozen=True, slots=True)
class RelationDrafts:
    contexts: tuple[ContextDraft, ...]
    relations: tuple[RelationDraft, ...]
    rejected: tuple[MeetingRelationKind | None, ...] = ()
    """출력 스키마를 어겨 옮기지 못한 항목마다 그 목록의 관계 종류 하나입니다. 맥락 설명이면 `None` 입니다."""


@dataclass(frozen=True, slots=True)
class ContextAddition:
    proposal: ProposalReference
    explanation: str
    citations: tuple[Tsid, ...]
    judgment: RelationJudgment

    def __post_init__(self) -> None:
        if not self.explanation.strip():
            raise ValueError("맥락 설명이 비었습니다")
        if self.judgment is RelationJudgment.PROPOSED and not self.citations:
            raise ValueError("맥락 설명에는 실제 전사 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class RelationResult:
    contexts: tuple[ContextAddition, ...]
    relations: tuple[MeetingRelation, ...]
    assignments: tuple[Assignment, ...] = ()
    """현재 할 일 명제마다 담당·기한 하나입니다. 할 일이 없는 회의는 비어 있습니다."""
    project_relations: tuple[MeetingProjectRelation, ...] = ()
    """이번 회의 명제 → 요청 승인 버전의 현재 지식 노드·할 일 관계입니다."""
    task_changes: tuple[TaskChange, ...] = ()
    """기존 할 일의 변경 제안입니다. 검토 표시용이고 사람이 반영합니다."""


class EvaluationAxis(StrEnum):
    DECISION_CLARITY = "DECISION_CLARITY"
    ACTION_SPECIFICITY = "ACTION_SPECIFICITY"
    REMAINING_QUESTIONS = "REMAINING_QUESTIONS"


@dataclass(frozen=True, slots=True)
class EvaluationObservation:
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: tuple[ProposalReference, ...]
    citations: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.observation.strip() or not self.suggestion.strip():
            raise ValueError("평가에는 관찰과 개선 제안이 필요합니다")
        if not self.proposals and not self.citations:
            raise ValueError("평가 관찰에는 원본 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class ObservationDraft:
    """모델이 낸 평가 관찰 하나를 라벨·번호 그대로 옮긴 것입니다. 해석은 `screen_evaluation` 이 합니다."""

    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: tuple[str, ...]
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class EvaluationDrafts:
    observations: tuple[ObservationDraft, ...]
    scope: str
    criteria: str
    unavailable_reason: str | None
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 관찰 수입니다."""


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    observations: tuple[EvaluationObservation, ...]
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
class RegionSuccess[T]:
    version: Tsid
    result: T


@dataclass(frozen=True, slots=True)
class RegionFailure:
    code: str
    detail: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.detail.strip():
            raise ValueError("영역 실패에는 오류 코드와 설명이 필요합니다")


type RegionResult = RelationResult | EvaluationResult | SummaryResult
"""영역 하나가 성공했을 때의 결과입니다. 영역과 결과 종류의 짝은 보관이 확인합니다."""


@dataclass(frozen=True, slots=True)
class MeetingResult:
    """요청한 모든 영역이 종결된 결과입니다. None은 미요청 영역에만 허용합니다."""

    requested: frozenset[AnalysisRegion]
    relations: RegionSuccess[RelationResult] | RegionFailure | None
    evaluation: RegionSuccess[EvaluationResult] | RegionFailure | None
    summary: RegionSuccess[SummaryResult] | RegionFailure | None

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
