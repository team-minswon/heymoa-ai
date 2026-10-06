"""할 일 명제의 담당·기한 판정에 오가는 값입니다.

판정 하나의 입력·초안·결과라 함께 바뀌어 한 파일에 둡니다.
"""

from dataclasses import dataclass
from datetime import date

from heymoa.application.dto.assignee import MeetingAssignee
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "AssigneeDraftDto",
    "AssignmentDto",
    "AssignmentDraftDto",
    "AssignmentDraftsDto",
    "AssignmentInputDto",
    "AssignmentWindowDto",
]


@dataclass(frozen=True, slots=True)
class AssignmentWindowDto:
    """할 일 하나와 모델에게 함께 보이는 발화입니다. 발화는 원본 순서입니다."""

    proposal: ProposalReferenceDto
    utterances: tuple[Tsid, ...]


@dataclass(frozen=True, slots=True)
class AssignmentInputDto:
    meeting: MeetingInputDto
    windows: tuple[AssignmentWindowDto, ...]


@dataclass(frozen=True, slots=True)
class AssigneeDraftDto:
    """모델이 적은 담당 번호 그대로입니다. 해석은 `screen_assignments` 가 합니다."""

    speaker: int | None
    participant: int | None


@dataclass(frozen=True, slots=True)
class AssignmentDraftDto:
    """모델이 할 일 하나에 낸 담당·기한을 번호·문자열 그대로 옮긴 것입니다."""

    action_item: int
    assignee: AssigneeDraftDto | None
    due: str | None
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AssignmentDraftsDto:
    items: tuple[AssignmentDraftDto, ...]
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 판정 수입니다."""


@dataclass(frozen=True, slots=True)
class AssignmentDto:
    """할 일 명제 하나의 담당·기한입니다. 정하지 못한 값은 None 입니다."""

    proposal: ProposalReferenceDto
    assignee: MeetingAssignee | None
    due: date | None
    citations: tuple[Tsid, ...]
