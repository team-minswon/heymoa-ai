"""요약 손실 기록의 누적 원장을 회의 분석 판정 입력으로 되살립니다."""

from collections.abc import Mapping
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.references import References
from benchmarks.experiment.recording import Row
from benchmarks.grading.claims.model_io.inputs import PairInput, Statements, Summary, SummaryLoss
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.models.judge_text import MeetingSubjectText
from benchmarks.meeting.cases import MeetingCase, meeting_input_from_session
from benchmarks.meeting.claims import MeetingTranscript, summary_loss, summary_statements
from benchmarks.meeting.subjects import summary_subjects
from heymoa.application.dto.meeting_analysis.input import (
    MeetingProposalDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "loss_input",
    "pair_input",
    "summary_claims",
    "summary_units",
]


def summary_units(
    row: Row, session: TranscriptSession, *, text: MeetingSubjectText
) -> tuple[Subject, ...]:
    return summary_subjects(row, _case(row, session), text=text)


def summary_claims(row: Row, session: TranscriptSession) -> tuple[Statements, ...]:
    return summary_statements(row, _case(row, session))


def loss_input(
    references: Mapping[str, References] | None, row: Row, session: TranscriptSession
) -> SummaryLoss:
    return summary_loss(references, row, _case(row, session))


def pair_input(row: Row, session: TranscriptSession, baseline: Row | None) -> PairInput:
    """병합 전 전체 전사 요약과 누적 명제 요약을 같은 전사 위에 놓습니다."""
    case = _case(row, session)
    loss = summary_loss(None, row, case)
    baseline_text = "\n".join(
        str(item.get("content", ""))
        for items in (baseline or {}).get("sections", {}).values()
        for item in items
    )
    candidate_text = "\n".join(sentence.text for sentence in loss.sentences)
    transcript = MeetingTranscript.of(case.inputs)
    return PairInput(
        transcript.evidence,
        transcript.scope,
        Summary("baseline", baseline_text),
        Summary("candidate", candidate_text),
    )


def _case(row: Row, session: TranscriptSession) -> MeetingCase:
    batches = [batch for batch in row.get("batches", ()) if "proposals" in batch]
    raw = batches[-1]["proposals"] if batches else ()
    proposals = tuple(_proposal(item) for item in raw)
    return MeetingCase(meeting_input_from_session(session, proposals), None)


def _proposal(raw: dict[str, Any]) -> MeetingProposalDto:
    close = CloseReason(raw["close_reason"]) if raw["close_reason"] else None
    resolves = raw.get("resolves")
    return MeetingProposalDto(
        ProposalReferenceDto(parse_tsid(raw["id"]), raw["revision"]),
        ProposalKind(raw["kind"]),
        raw["content"],
        ProposalStatus.CLOSED if close else ProposalStatus.OPEN,
        close,
        tuple(
            OriginalCitationDto(parse_tsid(item["segment_id"]), CitationRole(item["role"]))
            for item in raw["citations"]
        ),
        ProposalReferenceDto(parse_tsid(resolves["id"]), resolves["revision"])
        if resolves
        else None,
    )
