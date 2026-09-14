import json
from datetime import date
from pathlib import Path

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    AppliedRange,
    MeetingInput,
    MeetingProposal,
    MeetingSpeaker,
    MeetingUtterance,
    OriginalCitation,
    ProposalReference,
    SourceRead,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus


@pytest.fixture
def meeting() -> MeetingInput:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/cases.json"
    data = json.loads(path.read_text())
    proposals = tuple(
        MeetingProposal(
            reference=ProposalReference(Tsid(item["id"]), 1),
            kind=ProposalKind(item["kind"]),
            content=item["content"],
            status=ProposalStatus(item["status"]),
            close_reason=CloseReason(item["close_reason"]) if item["close_reason"] else None,
            citations=tuple(
                OriginalCitation(Tsid(id_), CitationRole.SUPPORTS) for id_ in item["citations"]
            ),
            resolves=ProposalReference(Tsid(item["resolves"]), 1) if "resolves" in item else None,
        )
        for item in data["proposals"]
    )
    return MeetingInput(
        note_id=Tsid(200),
        project_id=Tsid(201),
        read=SourceRead(
            1,
            1,
            4,
            True,
            True,
            True,
            True,
            (AppliedRange(Tsid(300), 1, 4, ApplyStatus.APPLIED),),
            speaker_source_revision=1,
        ),
        proposals=proposals,
        utterances=tuple(
            MeetingUtterance(
                Tsid(item["id"]),
                item["sequence"],
                item["text"],
                item["speaker_id"],
                item["started_at_ms"],
            )
            for item in data["utterances"]
        ),
        speakers=(MeetingSpeaker("speaker-a", None),),
        analysis_date=date(2026, 9, 11),
        approval_version=0,
        participants=(),
        agendas=(),
    )
