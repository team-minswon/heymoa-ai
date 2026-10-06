"""모델이 준 안건 경계로 명제를 안건과 해석 처리 단위로 나누는 규칙입니다. 모델 없이 코드가 정합니다."""

from datetime import date

import pytest

from heymoa.application.dto.meeting_analysis.agenda import AgendaDraftDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
    SourceReadDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_analysis.agenda.agendas import (
    ProposalTimeline,
    build_agendas,
)
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

POLICY = AgendaSummaryPolicy(
    min_agenda_proposals=3,
    max_unit_proposals=12,
    unit_timeout_seconds=60,
    max_concurrency=16,
    synthesize_with_reading=True,
    max_lead_decisions=7,
    screen_lead_candidates=True,
    reconcile_split_conclusions=True,
)


def ref(number: int) -> ProposalReferenceDto:
    return ProposalReferenceDto(Tsid(number), 1)


def proposal(
    number: int,
    sequence: int,
    kind: ProposalKind = ProposalKind.DECISION,
    reason: CloseReason | None = None,
) -> MeetingProposalDto:
    return MeetingProposalDto(
        ref(number),
        kind,
        f"명제 {number}",
        ProposalStatus.CLOSED if reason else ProposalStatus.OPEN,
        reason,
        (OriginalCitationDto(Tsid(1000 + sequence), CitationRole.SUPPORTS),),
    )


UTTERANCES = 30


def meeting(*proposals: MeetingProposalDto) -> MeetingInputDto:
    sequences = range(1, UTTERANCES + 1)
    return MeetingInputDto(
        Tsid(200),
        Tsid(201),
        SourceReadDto(1, 1, None, True, True, True, True, ()),
        proposals,
        tuple(
            MeetingUtteranceDto(Tsid(1000 + s), s, f"발화 {s}", None, s * 1000) for s in sequences
        ),
        (MeetingSpeakerDto("speaker-a", None),),
        date(2026, 9, 11),
        0,
        (),
        (),
    )


def flat(count: int) -> MeetingInputDto:
    """명제 번호와 첫 인용 발화 순이 같은 결정 `count` 개입니다."""
    return meeting(*(proposal(n, n) for n in range(1, count + 1)))


def sizes(inputs: MeetingInputDto, drafts: tuple[AgendaDraftDto, ...] | None) -> list[int]:
    return [
        len(s.proposals)
        for s in build_agendas(ProposalTimeline.of(inputs), drafts, POLICY).segments
    ]


def test_명제를_첫_인용_발화_순으로_늘어놓는다() -> None:
    inputs = meeting(proposal(1, 3), proposal(2, 1), proposal(3, 2))

    assert [p.reference for p in ProposalTimeline.of(inputs).ordered] == [ref(2), ref(3), ref(1)]


def test_철회한_명제는_안건에_넣지_않는다() -> None:
    inputs = meeting(
        *(proposal(n, n) for n in range(1, 4)), proposal(4, 4, reason=CloseReason.RETRACTED)
    )

    assert [p.reference for p in ProposalTimeline.of(inputs).ordered] == [ref(1), ref(2), ref(3)]


def test_모델_경계마다_안건_하나다() -> None:
    drafts = (AgendaDraftDto(1, "일정"), AgendaDraftDto(5, "예산"))

    assert sizes(flat(9), drafts) == [4, 5]


def test_하한보다_짧은_안건은_앞_안건에_붙는다() -> None:
    drafts = (AgendaDraftDto(1, "일정"), AgendaDraftDto(5, "잡담"), AgendaDraftDto(6, "예산"))

    assert [
        s.title for s in build_agendas(ProposalTimeline.of(flat(10)), drafts, POLICY).segments
    ] == [
        "일정",
        "예산",
    ]


def test_첫_안건이_짧으면_다음_안건과_합친다() -> None:
    drafts = (AgendaDraftDto(1, "인사"), AgendaDraftDto(2, "일정"), AgendaDraftDto(6, "예산"))

    assert sizes(flat(9), drafts) == [5, 4]


def test_상한을_넘는_안건도_안건_하나로_남는다() -> None:
    assert sizes(flat(14), (AgendaDraftDto(1, "일정"),)) == [14]


def test_상한을_넘는_안건은_처리_단위로만_고르게_나눈다() -> None:
    units = build_agendas(ProposalTimeline.of(flat(14)), (AgendaDraftDto(1, "일정"),), POLICY).units

    assert [len(unit.proposals) for unit in units] == [7, 7]


def test_처리_단위는_발화_순이고_자기_안건의_순번을_가리킨다() -> None:
    drafts = (AgendaDraftDto(1, "일정"), AgendaDraftDto(4, "예산"))
    units = build_agendas(ProposalTimeline.of(flat(6)), drafts, POLICY).units

    assert [(u.agenda, u.proposals) for u in units] == [
        (1, (ref(1), ref(2), ref(3))),
        (2, (ref(4), ref(5), ref(6))),
    ]


def test_안건_순번은_1부터_발화_순이다() -> None:
    drafts = (AgendaDraftDto(4, "예산"), AgendaDraftDto(1, "일정"))
    segments = build_agendas(ProposalTimeline.of(flat(6)), drafts, POLICY).segments

    assert [s.proposals[0] for s in segments] == [ref(1), ref(4)]


def test_경계가_첫_명제에서_시작하지_않아도_첫_명제부터_덮는다() -> None:
    assert sizes(flat(6), (AgendaDraftDto(3, "예산"),)) == [6]


def test_범위_밖_경계는_거절한다() -> None:
    with pytest.raises(ValueError, match="경계"):
        build_agendas(ProposalTimeline.of(flat(3)), (AgendaDraftDto(4, "예산"),), POLICY)


def test_빈_경계는_거절한다() -> None:
    with pytest.raises(ValueError, match="경계"):
        build_agendas(ProposalTimeline.of(flat(3)), (), POLICY)


def test_모델_경계가_없으면_개수로_자른다() -> None:
    """상한마다 자르고 자투리는 앞에 붙습니다. 25 개는 12 + 13 입니다."""
    agendas = build_agendas(ProposalTimeline.of(flat(25)), None, POLICY)

    assert [len(s.proposals) for s in agendas.segments] == [12, 13]


def test_빈_회의는_안건이_없다() -> None:
    agendas = build_agendas(ProposalTimeline.of(meeting()), None, POLICY)

    assert (agendas.segments, agendas.units) == ((), ())


def test_안건_안의_AGENDA_명제를_그_안건의_AGENDA_로_둔다() -> None:
    inputs = meeting(proposal(1, 1), proposal(2, 2, ProposalKind.AGENDA), proposal(3, 3))
    (segment,) = build_agendas(
        ProposalTimeline.of(inputs), (AgendaDraftDto(1, "일정"),), POLICY
    ).segments

    assert (segment.agenda, segment.proposals) == (ref(2), (ref(1), ref(2), ref(3)))


def test_모델이_준_제목을_안건에_싣는다() -> None:
    drafts = (AgendaDraftDto(1, "일정"), AgendaDraftDto(4, "예산"))
    assert [
        s.title for s in build_agendas(ProposalTimeline.of(flat(6)), drafts, POLICY).segments
    ] == [
        "일정",
        "예산",
    ]
