from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleProposalDto,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.services.agendas.inputs import (
    build_fresh_request,
    build_incremental_request,
)
from heymoa.application.services.agendas.resolve import resolve_answer
from heymoa.domain.value_objects.proposal import ProposalKind

P = [new_tsid() for _ in range(8)]
A, B, PLAN = new_tsid(), new_tsid(), new_tsid()


def _proposal(i: int) -> SettleProposalDto:
    return SettleProposalDto(P[i], ProposalKind.DECISION, f"명제 {i}", (i + 1,), "가", f"발화 {i}")


def _agenda(agenda_id: Tsid, title: str, members: list[int], planned: bool = False) -> AgendaDto:
    return AgendaDto(agenda_id, None, title, False, planned, tuple(P[i] for i in members))


def _answer(
    agendas: list[tuple[int, str]], members: list[tuple[int, int | None]]
) -> SettleAnswerDto:
    return SettleAnswerDto(
        tuple(SettledAgendaDto(n, t, False) for n, t in agendas),
        tuple((P[i], n) for i, n in members),
    )


PRIOR = NoteAgendasDto(
    5, (_agenda(A, "예산", [0, 1, 2, 3]), _agenda(B, "일정", [4]), _agenda(PLAN, "채용", [], True))
)


def test_incremental_sends_recent_representatives_and_unassigned() -> None:
    request, _ = build_incremental_request(PRIOR, [_proposal(i) for i in range(6)], 2)
    assert [p.id for p in request.proposals] == [P[2], P[3], P[4], P[5]]


def test_fresh_request_carries_only_planned_titles() -> None:
    request, numbering = build_fresh_request(PRIOR, [_proposal(i) for i in range(6)], None)
    assert (request.prior_titles, numbering) == ((("채용", False),), (PRIOR.agendas[2],))


def test_renumbered_agenda_keeps_id_by_overlap() -> None:
    request, numbering = build_fresh_request(PRIOR, [_proposal(i) for i in range(5)], None)
    answer = _answer([(7, "예산안")], [(i, 7) for i in range(4)] + [(4, None)])
    result = resolve_answer(PRIOR, numbering, request, answer, P[:5], 9)
    assert [(a.agenda_id, a.title) for a in result.agendas if a.proposal_ids] == [(A, "예산안")]


def test_planned_agenda_without_members_survives() -> None:
    request, numbering = build_fresh_request(PRIOR, [_proposal(i) for i in range(5)], None)
    answer = _answer([(7, "예산")], [(i, 7) for i in range(5)])
    result = resolve_answer(PRIOR, numbering, request, answer, P[:5], 9)
    assert PLAN in [a.agenda_id for a in result.agendas]


def test_planned_number_links_new_members() -> None:
    request, numbering = build_fresh_request(PRIOR, [_proposal(i) for i in range(6)], None)
    answer = _answer([(1, "채용")], [(5, 1)])
    result = resolve_answer(PRIOR, numbering, request, answer, P[:6], 9)
    assert result.agenda_of(P[5]) == result.agendas[-1]


def test_unsent_members_follow_their_merged_agenda() -> None:
    request, numbering = build_incremental_request(PRIOR, [_proposal(i) for i in range(5)], 1)
    answer = _answer([(1, "예산과 일정")], [(3, 1), (4, 1)])
    result = resolve_answer(PRIOR, numbering, request, answer, P[:5], 9)
    assert result.agenda_of(P[0]) == result.agenda_of(P[4])


def test_unmatched_agenda_becomes_new_ref() -> None:
    request, numbering = build_fresh_request(PRIOR, [_proposal(6)], None)
    answer = _answer([(9, "새 안건")], [(6, 9)])
    result = resolve_answer(PRIOR, numbering, request, answer, [P[6]], 9)
    assert [a.ref for a in result.agendas if a.proposal_ids] == ["new-9"]
