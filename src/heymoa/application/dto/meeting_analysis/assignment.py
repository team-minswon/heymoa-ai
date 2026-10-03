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
    assignee_candidates: tuple[AssigneeDraftDto, ...]
    due: str | None
    due_candidates: tuple[str, ...]
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AssignmentDraftsDto:
    items: tuple[AssignmentDraftDto, ...]
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 판정 수입니다."""


@dataclass(frozen=True, slots=True)
class AssignmentDto:
    """할 일 명제 하나의 담당·기한입니다. 값을 정하지 못했을 때만 후보를 둡니다."""

    proposal: ProposalReferenceDto
    assignee: MeetingAssignee | None
    assignee_candidates: tuple[MeetingAssignee, ...]
    due: date | None
    due_candidates: tuple[date, ...]
    citations: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if self.assignee is not None and self.assignee_candidates:
            raise ValueError("확정 담당과 담당 후보를 함께 둘 수 없습니다")
        if self.due is not None and self.due_candidates:
            raise ValueError("확정 기한과 기한 후보를 함께 둘 수 없습니다")
        if len(set(self.assignee_candidates)) != len(self.assignee_candidates) or len(
            set(self.due_candidates)
        ) != len(self.due_candidates):
            raise ValueError("담당·기한 후보가 중복되었습니다")
