from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto, MeetingLinkDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    MeetingProjectRelationDto,
    TaskChangeDto,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "AnalysisRegion",
    "EVALUATION_RETIRED",
    "ItemEnrichmentResultDto",
    "MODEL_BLOCKED",
    "REGION_FAILED",
    "RELATIONS_FAILED",
    "SUMMARY_SHAPE_RETIRED",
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
    ITEM_ENRICHMENT = "ITEM_ENRICHMENT"
    """할 일 명제의 담당·기한입니다. 화자가 정해진 뒤의 요청에서만 옵니다."""


@dataclass(frozen=True, slots=True)
class RelationResultDto:
    """회의 명제를 프로젝트 지식에 견준 결과입니다. 회의 안 관계는 실시간 흐름이 원장에 쌓습니다."""

    project_relations: tuple[MeetingProjectRelationDto, ...] = ()
    """이번 회의 명제 → 요청 승인 버전의 현재 지식 노드·할 일 관계입니다."""
    task_changes: tuple[TaskChangeDto, ...] = ()
    """기존 할 일의 변경 제안입니다. 검토 표시용이고 사람이 반영합니다."""
    meeting_links: tuple[MeetingLinkDto, ...] = ()
    """이번 명제 → 앞선 노트 명제의 연결입니다(APP-827). 화면 표시용이고 상태를 바꾸지 않습니다."""
    agenda_links: tuple[AgendaLinkDto, ...] = ()
    """이번 안건 → 앞선 노트 안건의 이어짐입니다(APP-827)."""
    conflicts: tuple[MeetingLinkDto, ...] = ()

    def __post_init__(self) -> None:
        if any(not link.fate.is_strong() for link in self.conflicts):
            raise ValueError("충돌 목록에는 강한 관계만 둘 수 있습니다")
        strong = {(link.source, link.target_note_id, link.target) for link in self.conflicts}
        weak = {(link.source, link.target_note_id, link.target) for link in self.meeting_links}
        if strong & weak:
            raise ValueError("같은 쌍을 강한 관계와 이어짐으로 중복 전송할 수 없습니다")


@dataclass(frozen=True, slots=True)
class ItemEnrichmentResultDto:
    assignments: tuple[AssignmentDto, ...]
    """현재 할 일 명제마다 담당·기한 하나입니다. 할 일이 없는 회의는 비어 있습니다."""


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

    @property
    def is_blocked(self) -> bool:
        """제공사가 막은 실패입니다. 다시 불러도 같아서 다른 실패보다 앞섭니다."""
        return self.code == MODEL_BLOCKED.code


MODEL_BLOCKED = RegionFailureDto("MODERATION_BLOCKED", "제공사가 회의 분석을 차단했습니다.")
RELATIONS_FAILED = RegionFailureDto("GENERATION_FAILED", "관계 판정을 완료하지 못했습니다.")
REGION_FAILED = RegionFailureDto("GENERATION_FAILED", "영역을 생성하지 못했습니다.")

EVALUATION_RETIRED = RegionFailureDto("REGION_RETIRED", "회의 평가는 더 이상 만들지 않습니다.")
"""옛 요청과 옛 보관본의 EVALUATION 을 닫는 실패입니다. 모델을 부르지 않습니다."""

SUMMARY_SHAPE_RETIRED = RegionFailureDto(
    "RESULT_SHAPE_RETIRED", "이전 모양으로 보관된 요약이라 다시 보낼 수 없습니다."
)
"""안건 묶음(clustering) 모양으로 보관된 옛 요약 성공을 읽은 자리입니다. 보낼 wire 모양이 없습니다."""

type RegionResult = RelationResultDto | SummaryResultDto | ItemEnrichmentResultDto
"""영역 하나가 성공했을 때의 결과입니다. 영역과 결과 종류의 짝은 보관이 확인합니다."""
