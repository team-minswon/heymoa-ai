"""노트 맥락·명제 피드·전사 구간 조회의 wire 모델을 담습니다."""

from pydantic import Field

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBriefDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    ProposalRevisionDto,
    SpokenLineDto,
)
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = [
    "FeedRevisionBody",
    "NoteContextBody",
    "ProposalChangesBody",
    "TranscriptSegmentsBody",
    "WorkspaceNoteBody",
    "WorkspaceNotesBody",
    "QueryTranscriptPageBody",
    "NoteTidyStatusBody",
]


class NoteTidyStatusBody(ServerBody):
    unnamed_speaker_count: int


class _QuerySpeakerBody(ServerBody):
    name: str | None
    label: str | None


class _QuerySpokenLineBody(ServerBody):
    text: str
    sequence: int
    started_at_ms: int
    speaker_label: str | None
    speaker: _QuerySpeakerBody | None

    def to_line(self) -> SpokenLineDto:
        name = (self.speaker.name or self.speaker.label) if self.speaker is not None else None
        return SpokenLineDto(
            self.text, self.started_at_ms, name or self.speaker_label or "", self.sequence
        )


class QueryTranscriptPageBody(ServerBody):
    segments: list[_QuerySpokenLineBody]
    through_sequence: int
    has_more: bool
    next_after_sequence: int | None
    meeting_ended: bool


def _status(value: str) -> MeetingStatus:
    return MeetingStatus(value) if value in MeetingStatus else MeetingStatus.ENDED


class TranscriptLineBody(ServerBody):
    text: str
    start_ms: int = 0
    speaker: str | None = None
    speaker_assigned: bool | None = None


class NoteSummaryBody(ServerBody):
    overview: str = ""
    action_items: str = ""
    decisions: str = ""


class NoteContextBody(ServerBody):
    note_id: str
    title: str = ""
    meeting_status: str = ""
    transcript: list[TranscriptLineBody] = Field(default_factory=list)
    analysis: NoteSummaryBody | None = None

    def to_snapshot(self) -> NoteSnapshotDto:
        return NoteSnapshotDto(
            note_id=self.note_id,
            title=self.title,
            status=_status(self.meeting_status),
            lines=tuple(
                SpokenLineDto(
                    line.text,
                    line.start_ms,
                    line.speaker or "",
                    speaker_assigned=line.speaker_assigned,
                )
                for line in self.transcript
            ),
            summary=NoteSummaryDto(
                overview=self.analysis.overview,
                action_items=self.analysis.action_items,
                decisions=self.analysis.decisions,
            )
            if self.analysis
            else None,
        )


class WorkspaceNoteBody(ServerBody):
    note_id: str
    title: str = ""
    project_id: str = ""
    project_title: str = ""
    meeting_status: str = ""
    created_at: str = ""
    has_analysis: bool = False

    def to_brief(self) -> NoteBriefDto:
        return NoteBriefDto(
            note_id=self.note_id,
            title=self.title,
            status=_status(self.meeting_status),
            project_id=self.project_id,
            project_title=self.project_title,
            created_at=self.created_at,
            has_summary=self.has_analysis,
        )


class WorkspaceNotesBody(ServerBody):
    notes: list[WorkspaceNoteBody] = Field(default_factory=list)


class FeedCitationBody(ServerBody):
    sequence: int


class FeedRevisionBody(ServerBody):
    """`ProposalChangesResponse` 의 판 하나입니다."""

    proposal_id: str
    revision: int
    kind: ProposalKind
    status: ProposalStatus
    close_reason: CloseReason | None = None
    content: str
    citations: list[FeedCitationBody] = Field(default_factory=list)

    def to_revision(self) -> ProposalRevisionDto:
        """판을 `ProposalRevisionDto` 로 옮깁니다."""
        return ProposalRevisionDto(
            revision=self.revision,
            kind=self.kind,
            status=self.status,
            close_reason=self.close_reason,
            content=self.content,
            cited_sequences=tuple(each.sequence for each in self.citations),
        )


class FeedChangeBody(ServerBody):
    """명제 피드의 변경 한 행입니다."""

    cursor: str
    revisions: list[FeedRevisionBody] = Field(default_factory=list)


class ProposalChangesBody(ServerBody):
    changes: list[FeedChangeBody] = Field(default_factory=list)


class TranscriptSegmentBody(ServerBody):
    sequence: int
    text: str
    started_at_ms: int = 0
    speaker_label: str | None = None

    def to_line(self) -> SpokenLineDto:
        return SpokenLineDto(self.text, self.started_at_ms, self.speaker_label or "", self.sequence)


class TranscriptSegmentsBody(ServerBody):
    segments: list[TranscriptSegmentBody] = Field(default_factory=list)
