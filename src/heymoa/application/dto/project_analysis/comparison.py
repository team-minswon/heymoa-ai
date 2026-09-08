from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_analysis.input import ApprovedReference, TaskStatus
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ReviewSupport", "ContentChange", "TextChange", "ApprovedUpdate", "NewApproval"]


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
