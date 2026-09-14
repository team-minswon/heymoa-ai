from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

if TYPE_CHECKING:
    from heymoa.application.dto.meeting_analysis.review import (
        AnalysisReference,
        ReviewItem,
        ReviewSnapshot,
    )

__all__ = [
    "AppliedRange",
    "MeetingAgenda",
    "MeetingInput",
    "MeetingParticipant",
    "MeetingProposal",
    "MeetingSpeaker",
    "MeetingUtterance",
    "OriginalCitation",
    "ParticipantKind",
    "ProposalReference",
    "SourceRead",
]


# 같은 읽기의 원본을 구성하는 값들입니다. 전체 참조 검사는 MeetingInput에서 합니다.
@dataclass(frozen=True, slots=True)
class ProposalReference:
    id: Tsid
    revision: int

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("명제 revision은 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class OriginalCitation:
    segment_id: Tsid
    role: CitationRole


@dataclass(frozen=True, slots=True)
class MeetingProposal:
    reference: ProposalReference
    kind: ProposalKind
    content: str
    status: ProposalStatus
    close_reason: CloseReason | None
    citations: tuple[OriginalCitation, ...]
    resolves: ProposalReference | None = None

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("원본 명제 내용은 비어 있을 수 없습니다")
        if (self.status is ProposalStatus.OPEN) != (self.close_reason is None):
            raise ValueError("명제 상태와 종료 사유가 일치하지 않습니다")
        if self.close_reason is CloseReason.RESOLVED and self.kind is not ProposalKind.QUESTION:
            raise ValueError("RESOLVED는 QUESTION에만 허용됩니다")


@dataclass(frozen=True, slots=True)
class MeetingSpeaker:
    id: str
    name: str | None

    def __post_init__(self) -> None:
        if not self.id.strip() or (self.name is not None and not self.name.strip()):
            raise ValueError("화자 식별자와 알려진 이름은 비어 있을 수 없습니다")


@dataclass(frozen=True, slots=True)
class MeetingUtterance:
    id: Tsid
    sequence: int
    text: str
    speaker_id: str | None
    started_at_ms: int | None = None
    """회의 분석 입력이면 반드시 있습니다. 행동 맥락 조회의 발화는 시각을 받지 않습니다."""

    def __post_init__(self) -> None:
        if self.sequence < 1 or not self.text.strip():
            raise ValueError("전사 sequence와 내용이 올바르지 않습니다")
        if self.started_at_ms is not None and self.started_at_ms < 0:
            raise ValueError("발화 시작 시각은 음수일 수 없습니다")


class ParticipantKind(StrEnum):
    """회의를 넘어 같은 사람을 가리키는 식별자의 종류입니다."""

    USER = "USER"
    GUEST = "GUEST"


@dataclass(frozen=True, slots=True)
class MeetingParticipant:
    kind: ParticipantKind
    id: Tsid
    name: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("참여자 표시 이름은 비어 있을 수 없습니다")


@dataclass(frozen=True, slots=True)
class MeetingAgenda:
    """회의 전에 사람이 정한 안건입니다. 판정의 맥락으로만 읽고 참조하지 않습니다."""

    id: Tsid
    content: str

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("사전 안건 내용은 비어 있을 수 없습니다")


@dataclass(frozen=True, slots=True)
class AppliedRange:
    run_id: Tsid
    from_sequence: int
    to_sequence: int
    status: ApplyStatus

    def __post_init__(self) -> None:
        if not 1 <= self.from_sequence <= self.to_sequence:
            raise ValueError("반영 구간이 올바르지 않습니다")


@dataclass(frozen=True, slots=True)
class SourceRead:
    """원본과 함께 읽은 저장 사실입니다. 준비 성공 여부는 담지 않습니다."""

    transcript_revision: int | None
    speaker_revision: int | None
    boundary_sequence: int | None
    meeting_ended: bool
    complete: bool
    consistent: bool
    speakers_processed: bool
    applies: tuple[AppliedRange, ...]
    """원본과 같은 읽기에 포함된 저장 반영 순서입니다. 실행 식별자 정렬로 대신하지 않습니다."""
    speaker_source_revision: int | None = None
    """화자 처리 대상의 저장 출처입니다. 없는 버전을 현재 전사 버전으로 채우지 않습니다."""
    speaker_source_segment_ids: tuple[Tsid, ...] | None = None
    """실제로 매핑한 불변 전사 대상입니다. None과 빈 대상을 구분합니다."""
    apply_order_known: bool = True
    """반영 배열의 실제 종결 순서 출처가 있는지 나타냅니다."""

    def __post_init__(self) -> None:
        if any(
            value is not None and value < 0
            for value in (
                self.transcript_revision,
                self.speaker_revision,
                self.speaker_source_revision,
            )
        ):
            raise ValueError("원본 버전은 음수일 수 없습니다")
        if self.boundary_sequence is not None and self.boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        if len({run.run_id for run in self.applies}) != len(self.applies):
            raise ValueError("반영 이력의 실행 식별자가 중복되었습니다")
        targets = self.speaker_source_segment_ids
        if targets is not None and len(set(targets)) != len(targets):
            raise ValueError("화자 처리 대상 ID가 중복되었습니다")


@dataclass(frozen=True, slots=True)
class MeetingInput:
    """이 회의·프로젝트의 전체 원본입니다. 배열 순서가 모델용 1 기반 번호와 대응합니다."""

    note_id: Tsid
    project_id: Tsid
    read: SourceRead
    proposals: tuple[MeetingProposal, ...]
    utterances: tuple[MeetingUtterance, ...]
    speakers: tuple[MeetingSpeaker, ...]
    analysis_date: date
    """상대 기한을 계산하는 기준입니다. 서버가 회의 종료 날짜로 정해 재요청에도 바뀌지 않습니다."""
    approval_version: int
    """충돌 판정이 읽는 프로젝트 판입니다."""
    participants: tuple[MeetingParticipant, ...]
    agendas: tuple[MeetingAgenda, ...]
    review: ReviewSnapshot | None = None

    @property
    def analysis_items(self) -> tuple[MeetingProposal | ReviewItem, ...]:
        if self.review is None:
            return self.proposals
        return tuple(item for item in self.review.items if item.included)

    @property
    def current_items(self) -> tuple[MeetingProposal | ReviewItem, ...]:
        """철회하지 않은 명제입니다. 담당·기한과 프로젝트 대비는 이것들만 판정합니다."""
        return tuple(
            item
            for item in self.analysis_items
            if not (
                isinstance(item, MeetingProposal) and item.close_reason is CloseReason.RETRACTED
            )
        )

    def proposal_numbers(self) -> OrdinalTable[AnalysisReference]:
        """모델이 보는 명제 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
        return OrdinalTable(item.reference for item in self.analysis_items)

    def utterance_numbers(self) -> OrdinalTable[Tsid]:
        return OrdinalTable(item.id for item in self.utterances)

    def speaker_numbers(self) -> OrdinalTable[str]:
        return OrdinalTable(item.id for item in self.speakers)

    def to_transcript(self) -> Transcript:
        """보조 전사 색인이 자르는 전사입니다. 끝 시각을 받지 않아 시작 시각을 끝으로도 씁니다."""
        return Transcript(
            tuple(
                TranscriptSegment(item.id, item.text, started, started)
                for item in self.utterances
                if (started := item.started_at_ms) is not None
            )
        )

    def __post_init__(self) -> None:
        proposals = {item.reference.id: item for item in self.proposals}
        utterances = {item.id: item for item in self.utterances}
        if len(proposals) != len(self.proposals):
            raise ValueError("원본 ID가 중복되었습니다")
        _require_transcript_references(self.utterances, self.speakers)
        if any(item.started_at_ms is None for item in self.utterances):
            raise ValueError("회의 분석 입력의 발화에는 시작 시각이 있어야 합니다")
        if self.approval_version < 0:
            raise ValueError("프로젝트 판은 음수일 수 없습니다")
        if len({(item.kind, item.id) for item in self.participants}) != len(self.participants):
            raise ValueError("참여자가 중복되었습니다")
        if len({item.id for item in self.agendas}) != len(self.agendas):
            raise ValueError("사전 안건 ID가 중복되었습니다")
        for item in self.proposals:
            if any(citation.segment_id not in utterances for citation in item.citations):
                raise ValueError("명제의 전사 근거가 입력에 없습니다")
            self._require_link(item.resolves, ProposalKind.QUESTION, proposals)
        if self.review is not None:
            self.review.require_sources(self.proposals, frozenset(utterances))

    def _require_link(
        self,
        reference: ProposalReference | None,
        kind: ProposalKind,
        proposals: dict[Tsid, MeetingProposal],
    ) -> None:
        if reference is None:
            return
        target = proposals.get(reference.id)
        if target is None or target.reference != reference or target.kind is not kind:
            raise ValueError("기존 명제 연결의 참조·revision·유형이 올바르지 않습니다")


def _require_transcript_references(
    utterances: tuple[MeetingUtterance, ...], speakers: tuple[MeetingSpeaker, ...]
) -> None:
    if len({item.id for item in utterances}) != len(utterances):
        raise ValueError("원본 ID가 중복되었습니다")
    speaker_ids = {item.id for item in speakers}
    if len(speaker_ids) != len(speakers):
        raise ValueError("화자 ID가 중복되었습니다")
    sequences = tuple(item.sequence for item in utterances)
    if sequences != tuple(sorted(set(sequences))):
        raise ValueError("전사는 sequence 순서로 중복 없이 제공해야 합니다")
    if any(
        item.speaker_id is not None and item.speaker_id not in speaker_ids for item in utterances
    ):
        raise ValueError("전사의 화자 참조가 입력에 없습니다")
