from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.prose import AgendaProseDraftDto
from heymoa.application.dto.meeting_analysis.settled_agendas import ProposalTimeline
from heymoa.application.services.meeting_analysis.agenda.agenda_summary import (
    build_fallback_section,
    build_overview_input,
    build_section,
)
from heymoa.application.services.meeting_analysis.agenda.agendas import build_agendas
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.policies.loading import load_policies


def _overview(meeting: MeetingInputDto) -> tuple[tuple[str, ...], tuple[str, ...]]:
    policy = load_policies().meeting_analysis.agenda_summary
    agendas = build_agendas(ProposalTimeline.of(meeting), policy)
    inputs = build_overview_input(meeting, (build_fallback_section(agendas, 1, "안건 1"),))
    agenda = inputs.agendas[0]
    return tuple(p.content for p in agenda.decisions), tuple(p.content for p in agenda.open_items)


def test_정리_입력은_철회한_결정과_닫힌_질문을_제외합니다(meeting: MeetingInputDto) -> None:
    assert _overview(meeting) == (
        (
            "서버 캐시를 도입합니다.",
            "캐시를 적용합니다.",
            "부하 테스트를 실행합니다.",
            "회의실을 예약합니다.",
        ),
        ("조회 지연 문제가 있습니다.",),
    )


def test_열린_상태여도_답이_붙은_질문은_정리의_열린_질문에서_제외합니다(
    meeting: MeetingInputDto,
) -> None:
    proposals = tuple(
        replace(item, status=ProposalStatus.OPEN, close_reason=None)
        if item.kind is ProposalKind.QUESTION
        else item
        for item in meeting.proposals
    )

    assert _overview(replace(meeting, proposals=proposals))[1] == ("조회 지연 문제가 있습니다.",)


def test_안건_요약의_계약_길이를_넘으면_단위_실패로_넘깁니다(meeting: MeetingInputDto) -> None:
    policy = load_policies().meeting_analysis.agenda_summary
    agendas = build_agendas(ProposalTimeline.of(meeting), policy)

    with pytest.raises(ValueError, match="길이"):
        build_section(agendas, 1, AgendaProseDraftDto("제목", "가" * 1001, (1,)))
