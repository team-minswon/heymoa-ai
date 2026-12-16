from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.services.agendas.inputs import (
    build_incremental_request,
    build_settle_request,
)
from heymoa.application.services.agendas.resolve import to_note_agendas
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

P = [new_tsid() for _ in range(8)]
A, B, PLAN = new_tsid(), new_tsid(), new_tsid()


def _proposal(i: int) -> SettleProposalDto:
    return SettleProposalDto(P[i], ProposalKind.DECISION, f"명제 {i}", (i + 1,), "가", f"발화 {i}")


def _agenda(agenda_id: Tsid, title: str, members: list[int]) -> AgendaDto:
    return AgendaDto(agenda_id, None, title, False, tuple(P[i] for i in members))


def _answer(
    agendas: list[tuple[int, str]], members: list[tuple[int, int | None]]
) -> SettleAnswerDto:
    return SettleAnswerDto(
        tuple(SettledAgendaDto(n, t, False) for n, t in agendas),
        tuple((P[i], n) for i, n in members),
    )


PRIOR = NoteAgendasDto(
    5, (_agenda(A, "예산", [0, 1, 2, 3]), _agenda(B, "일정", [4]), _agenda(PLAN, "채용", [5]))
)


def test_incremental_sends_recent_representatives_and_unassigned() -> None:
    request, _ = build_incremental_request(PRIOR, [_proposal(i) for i in range(6)], 2)
    assert [p.id for p in request.proposals] == [P[2], P[3], P[4], P[5]]


def test_below_full_threshold_sends_every_proposal_with_prior_members() -> None:
    policy = load_policies().agendas.model_copy(update={"full_until_proposals": 7})
    request, numbering = build_settle_request(PRIOR, [_proposal(i) for i in range(6)], policy)
    assert (len(request.prior_members), numbering) == (6, PRIOR.agendas)


def test_no_prior_agendas_sends_every_proposal_without_anchor() -> None:
    request, numbering = _unanchored(6)
    assert (len(request.proposals), request.prior_titles, numbering) == (6, (), ())


def _unanchored(count: int) -> tuple[SettleRequestDto, tuple[AgendaDto, ...]]:
    return build_incremental_request(NoteAgendasDto(5, ()), [_proposal(i) for i in range(count)], 2)


def test_renumbered_agenda_keeps_id_by_overlap() -> None:
    request, numbering = _unanchored(5)
    answer = _answer([(7, "예산안")], [(i, 7) for i in range(4)] + [(4, None)])
    result = to_note_agendas(PRIOR, numbering, request, answer, P[:5], 9)
    assert [(a.agenda_id, a.title) for a in result.agendas if a.proposal_ids] == [(A, "예산안")]


def test_agenda_left_without_members_is_dropped() -> None:
    request, numbering = _unanchored(6)
    answer = _answer([(7, "예산")], [(i, 7) for i in range(6)])
    result = to_note_agendas(PRIOR, numbering, request, answer, P[:6], 9)
    assert [a.agenda_id for a in result.agendas] == [A]


def test_unsent_members_follow_their_merged_agenda() -> None:
    request, numbering = build_incremental_request(PRIOR, [_proposal(i) for i in range(5)], 1)
    answer = _answer([(1, "예산과 일정")], [(3, 1), (4, 1)])
    result = to_note_agendas(PRIOR, numbering, request, answer, P[:5], 9)
    assert result.agenda_of(P[0]) == result.agenda_of(P[4])


def test_unmatched_agenda_becomes_new_ref() -> None:
    request, numbering = build_incremental_request(NoteAgendasDto(5, ()), [_proposal(6)], 2)
    answer = _answer([(9, "새 안건")], [(6, 9)])
    result = to_note_agendas(PRIOR, numbering, request, answer, [P[6]], 9)
    assert [a.ref for a in result.agendas if a.proposal_ids] == ["new-9"]


def test_member_missing_from_answer_keeps_its_agenda() -> None:
    """모델이 보낸 명제 하나를 답에서 빠뜨려도 그 명제의 직전 소속을 지우지 않습니다."""
    request, numbering = build_incremental_request(PRIOR, [_proposal(i) for i in range(6)], 2)
    answer = _answer([(1, "예산"), (2, "일정"), (3, "채용")], [(3, 1), (4, 2), (5, 3)])
    result = to_note_agendas(PRIOR, numbering, request, answer, P[:6], 9)
    assert result.agenda_of(P[2]) == result.agenda_of(P[3])


def test_member_answered_unassigned_leaves_its_agenda() -> None:
    """「소속 없음」으로 답한 명제는 빠뜨린 명제와 달리 안건에서 뺍니다."""
    request, numbering = build_incremental_request(PRIOR, [_proposal(i) for i in range(6)], 2)
    answer = _answer([(1, "예산"), (2, "일정"), (3, "채용")], [(2, None), (3, 1), (4, 2), (5, 3)])
    result = to_note_agendas(PRIOR, numbering, request, answer, P[:6], 9)
    assert result.agenda_of(P[2]) is None
