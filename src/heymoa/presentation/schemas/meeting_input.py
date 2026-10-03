from datetime import date
from typing import Annotated

from pydantic import AfterValidator, Field, StrictBool, StrictStr

from heymoa.application.dto.meeting_analysis.input import (
    AppliedRangeDto,
    MeetingAgendaDto,
    MeetingInputDto,
    MeetingParticipantDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ParticipantKind,
    ProposalReferenceDto,
    SourceReadDto,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.presentation.schemas.base import Wire

__all__ = ["MeetingInputBody", "MeetingTsid"]

type MeetingTsid = Annotated[
    str,
    Field(strict=True, pattern=CANONICAL_TSID),
    AfterValidator(validate_tsid_wire),
]
type _Positive = Annotated[int, Field(strict=True, gt=0)]
type _NonNegative = Annotated[int, Field(strict=True, ge=0)]


class _ProposalReferenceBody(Wire):
    proposal_id: MeetingTsid
    revision: _Positive

    def to_value(self) -> ProposalReferenceDto:
        return ProposalReferenceDto(parse_tsid(self.proposal_id), self.revision)


class _OriginalCitationBody(Wire):
    segment_id: MeetingTsid
    role: CitationRole

    def to_value(self) -> OriginalCitationDto:
        return OriginalCitationDto(parse_tsid(self.segment_id), self.role)


class _MeetingProposalBody(Wire):
    reference: _ProposalReferenceBody
    kind: ProposalKind
    content: StrictStr
    status: ProposalStatus
    close_reason: CloseReason | None
    citations: list[_OriginalCitationBody]
    resolves: _ProposalReferenceBody | None = None

    def to_value(self) -> MeetingProposalDto:
        return MeetingProposalDto(
            self.reference.to_value(),
            self.kind,
            self.content,
            self.status,
            self.close_reason,
            tuple(item.to_value() for item in self.citations),
            self.resolves.to_value() if self.resolves is not None else None,
        )


class _MeetingUtteranceBody(Wire):
    id: MeetingTsid
    sequence: _Positive
    text: StrictStr
    speaker_id: StrictStr | None
    started_at_ms: _NonNegative

    def to_value(self) -> MeetingUtteranceDto:
        return MeetingUtteranceDto(
            parse_tsid(self.id), self.sequence, self.text, self.speaker_id, self.started_at_ms
        )


class _MeetingSpeakerBody(Wire):
    id: StrictStr
    name: StrictStr | None

    def to_value(self) -> MeetingSpeakerDto:
        return MeetingSpeakerDto(self.id, self.name)


class _MeetingParticipantBody(Wire):
    type: ParticipantKind
    id: MeetingTsid
    name: StrictStr

    def to_value(self) -> MeetingParticipantDto:
        return MeetingParticipantDto(self.type, parse_tsid(self.id), self.name)


class _MeetingAgendaBody(Wire):
    agenda_id: MeetingTsid
    content: StrictStr

    def to_value(self) -> MeetingAgendaDto:
        return MeetingAgendaDto(parse_tsid(self.agenda_id), self.content)


class _AppliedRangeBody(Wire):
    run_id: MeetingTsid
    from_sequence: _Positive
    to_sequence: _Positive
    status: ApplyStatus

    def to_value(self) -> AppliedRangeDto:
        return AppliedRangeDto(
            parse_tsid(self.run_id), self.from_sequence, self.to_sequence, self.status
        )


class _SourceReadBody(Wire):
    transcript_revision: _NonNegative | None
    speaker_revision: _NonNegative | None
    speaker_source_revision: _NonNegative | None
    boundary_sequence: _NonNegative | None
    meeting_ended: StrictBool
    complete: StrictBool
    consistent: StrictBool
    speakers_processed: StrictBool
    applies: list[_AppliedRangeBody]
    speaker_source_segment_ids: list[MeetingTsid] | None = None
    apply_order_known: StrictBool = True

    def to_value(self) -> SourceReadDto:
        return SourceReadDto(
            self.transcript_revision,
            self.speaker_revision,
            self.boundary_sequence,
            self.meeting_ended,
            self.complete,
            self.consistent,
            self.speakers_processed,
            tuple(item.to_value() for item in self.applies),
            self.speaker_source_revision,
            tuple(parse_tsid(item) for item in self.speaker_source_segment_ids)
            if self.speaker_source_segment_ids is not None
            else None,
            self.apply_order_known,
        )


class MeetingInputBody(Wire):
    note_id: MeetingTsid
    project_id: MeetingTsid
    read: _SourceReadBody
    proposals: list[_MeetingProposalBody]
    utterances: list[_MeetingUtteranceBody]
    speakers: list[_MeetingSpeakerBody]
    analysis_date: date
    approval_version: _NonNegative
    participants: list[_MeetingParticipantBody]
    agendas: list[_MeetingAgendaBody]

    def to_input(self) -> MeetingInputDto:
        """누락 원본을 보충하지 않고 참조를 검증해 안쪽 입력으로 옮깁니다."""
        return MeetingInputDto(
            parse_tsid(self.note_id),
            parse_tsid(self.project_id),
            self.read.to_value(),
            tuple(item.to_value() for item in self.proposals),
            tuple(item.to_value() for item in self.utterances),
            tuple(item.to_value() for item in self.speakers),
            self.analysis_date,
            self.approval_version,
            tuple(item.to_value() for item in self.participants),
            tuple(item.to_value() for item in self.agendas),
        )
