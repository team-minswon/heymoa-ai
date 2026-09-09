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

# APP-462 action-context 계약(docs f81648e)의 요청 상한입니다. 넘기면 서버가 400 을 냅니다.
_MAX_SURROUNDING_SEGMENTS = 20
_MAX_SEGMENTS = 100
_MAX_CHARACTERS = 100_000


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
        if not 0 <= self.surrounding_segments <= _MAX_SURROUNDING_SEGMENTS:
            raise ValueError("주변 발언 범위는 0~20이어야 합니다")
        if self.max_history < 1:
            raise ValueError("이력 한도는 양수여야 합니다")
        if not (
            1 <= self.max_segments <= _MAX_SEGMENTS and 1 <= self.max_characters <= _MAX_CHARACTERS
        ):
            raise ValueError("읽기 한도는 계약 상한 안의 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class ActionSegmentBinding:
    segment_id: Tsid
    speaker_label: str | None
    confirmed: bool
    participant_id: Tsid | None
    user_id: Tsid | None
    name: str | None

    def __post_init__(self) -> None:
        if not self.confirmed and any(
            value is not None for value in (self.participant_id, self.user_id, self.name)
        ):
            raise ValueError("확인되지 않은 화자에 참여자 정보를 채울 수 없습니다")
        if self.participant_id is None and (self.user_id is not None or self.name is not None):
            raise ValueError("참여자 없는 계정·이름 연결은 올바르지 않습니다")
        if self.participant_id is not None and self.name is None:
            raise ValueError("연결된 참여자의 저장 이름이 필요합니다")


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
    bindings: tuple[ActionSegmentBinding, ...] | None = None
    review_id: Tsid | None = None
    review_revision: int | None = None
    assignee_text: str | None = None
    due_text: str | None = None

    def __post_init__(self) -> None:
        self._require_bindings()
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

    def _require_bindings(self) -> None:
        if (self.review_id is None) != (self.review_revision is None):
            raise ValueError("검토본 ID와 revision을 함께 제공해야 합니다")
        if self.review_revision is not None and self.review_revision < 1:
            raise ValueError("검토본 revision은 양수여야 합니다")
        if self.bindings is not None:
            ids = {binding.segment_id for binding in self.bindings}
            if len(ids) != len(self.bindings) or ids != {item.id for item in self.utterances}:
                raise ValueError("반환한 발화마다 하나의 화자 연결 사실이 필요합니다")

    @property
    def characters(self) -> int:
        return (
            len(self.item.content)
            + sum(len(item.text) for item in self.utterances)
            + sum(len(item.content) for item in self.history or ())
            + sum(len(item.name or "") for item in self.speakers)
            + sum(len(item.name or "") for item in self.bindings or ())
            + len(self.assignee_text or "")
            + len(self.due_text or "")
        )
