from dataclasses import replace

import pytest
from tests.unit.application.meeting_analysis import conftest as base

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus

meeting = base.meeting


@pytest.fixture
def structured_meeting(meeting: MeetingInputDto) -> MeetingInputDto:
    facts = (
        (ProposalKind.AGENDA, "조회 성능 개선을 논의합니다."),
        (ProposalKind.STATUS_REPORT, "캐시를 적용했지만 성능 효과는 아직 확인하지 못했습니다."),
        (
            ProposalKind.INSIGHT,
            "반복 조회가 병목이라는 관찰을 근거로 서버 캐시 도입을 결정했습니다.",
        ),
    )
    added = tuple(
        MeetingProposalDto(
            ProposalReferenceDto(Tsid(8 + index), 1),
            kind,
            content,
            ProposalStatus.OPEN,
            None,
            (OriginalCitationDto(Tsid(105 + index), CitationRole.SUPPORTS),),
        )
        for index, (kind, content) in enumerate(facts)
    )
    return replace(
        meeting,
        proposals=(*meeting.proposals, *added),
        utterances=(
            *meeting.utterances,
            *(
                MeetingUtteranceDto(Tsid(105 + index), 5 + index, content, None, (5 + index) * 1000)
                for index, (_, content) in enumerate(facts)
            ),
        ),
        read=replace(
            meeting.read,
            boundary_sequence=7,
            applies=(replace(meeting.read.applies[0], to_sequence=7),),
        ),
    )
