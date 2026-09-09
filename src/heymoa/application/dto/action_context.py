from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import (
    MeetingSpeaker,
    MeetingUtterance,
    require_transcript_references,
)
from heymoa.application.dto.meeting_analysis.review import ReviewItem, ReviewReference
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind


@dataclass(frozen=True, slots=True)
class ActionContextQuery:
    reader: KnowledgeReader
    project_id: Tsid
    note_id: Tsid
    target: ReviewReference
    surrounding_segments: int
    """각 직접 근거의 앞뒤에서 각각 읽을 최대 발언 수입니다."""
    max_segments: int
    """직접 근거를 포함한 전체 발언 수입니다. 근거만으로 초과하면 읽기가 실패합니다."""
    max_history: int
    max_characters: int

    def __post_init__(self) -> None:
        if self.surrounding_segments < 0:
            raise ValueError("주변 발언 범위는 음수일 수 없습니다")
        if min(self.max_segments, self.max_history, self.max_characters) < 1:
            raise ValueError("읽기 한도는 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class ActionContext:
    project_id: Tsid
    note_id: Tsid
    item: ReviewItem
    utterances: tuple[MeetingUtterance, ...]
    speakers: tuple[MeetingSpeaker, ...]
    history: tuple[ReviewItem, ...] | None
    meeting_time: datetime | None
    truncated: bool

    def __post_init__(self) -> None:
        if self.item.kind is not ProposalKind.ACTION_ITEM or not self.item.included:
            raise ValueError("포함된 액션 아이템만 재분석할 수 있습니다")
        if self.meeting_time is not None and self.meeting_time.utcoffset() is None:
            raise ValueError("회의 시각에는 시간대가 필요합니다")
        segments = {item.id for item in self.utterances}
        require_transcript_references(self.utterances, self.speakers)
        if not self.item.citations or any(
            citation.segment_id not in segments for citation in self.item.citations
        ):
            raise ValueError("액션 아이템의 직접 근거가 필요합니다")
        history = self.history or ()
        revisions = tuple(item.reference.revision for item in history)
        if revisions != tuple(sorted(set(revisions))) or any(
            item.reference.id != self.item.reference.id
            or item.reference.revision >= self.item.reference.revision
            for item in history
        ):
            raise ValueError("이력은 같은 검토 항목의 이전 revision 순서여야 합니다")

    @property
    def characters(self) -> int:
        return (
            len(self.item.content)
            + sum(len(item.text) for item in self.utterances)
            + sum(len(item.content) for item in self.history or ())
            + sum(len(item.name or "") for item in self.speakers)
        )
