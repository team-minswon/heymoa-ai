"""모델의 확정 답을 노트의 안건 묶음으로 풉니다. 번호를 직전 안건 id 에 잇고, 보내지 않은 명제의 소속을 정합니다."""

from collections import Counter
from collections.abc import Sequence

from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["to_note_agendas"]

_Target = Tsid | str
"""이어 쓰는 안건은 agendaId, 새 안건은 임시 참조(ref)입니다."""


def to_note_agendas(
    prior: NoteAgendasDto,
    numbering: tuple[AgendaDto, ...],
    request: SettleRequestDto,
    answer: SettleAnswerDto,
    all_proposals: Sequence[Tsid],
    as_of_sequence: int,
) -> NoteAgendasDto:
    """확정 답을 노트의 안건 묶음 전체로 만듭니다.

    안건 번호는 먼저 소속이 가장 많이 겹치는 직전 안건에 일대일로 잇고, 남은 번호가 출발점 번호와 같으면
    그 안건을 잇습니다. 둘 다 아니면 새 안건입니다. 보내지 않았거나 답에서 빠진 명제는
    직전 안건의 대표가 가장 많이 옮겨 간 안건을 따라가야 합치기·빼기가 남습니다. 소속이 없어진 안건은
    지웁니다.

    Args:
        numbering: 요청의 안건 번호 1… 이 가리키는 출발점 안건.
        all_proposals: 노트의 열린 명제 전부. 보내지 않은 명제의 소속도 여기서 정합니다.
    """
    sent = {p.id for p in request.proposals}
    got = {p: n for p, n in answer.members if p in sent}
    by_number = {a.number: a for a in answer.agendas}
    target = _match_numbers(prior, numbering, got, set(by_number))
    follow = _follow_moves(prior, got, target)
    members: dict[Tsid, _Target | None] = {}
    for proposal in all_proposals:
        before = prior.agenda_of(proposal)
        if proposal in got:
            number = got[proposal]
            members[proposal] = None if number is None else target.get(number)
        elif before is not None:  # 보내지 않았거나 답에서 빠진 명제는 직전 소속을 따라갑니다
            key = before.key
            members[proposal] = follow.get(key, key)
    return NoteAgendasDto(as_of_sequence, _agendas(prior, by_number, target, members))


def _match_numbers(
    prior: NoteAgendasDto,
    numbering: tuple[AgendaDto, ...],
    got: dict[Tsid, int | None],
    numbers: set[int],
) -> dict[int, _Target]:
    overlap = Counter(
        (n, before.key)
        for p, n in got.items()
        if n in numbers and (before := prior.agenda_of(p)) is not None
    )
    target: dict[int, _Target] = {}
    for (number, key), _ in overlap.most_common():
        if number not in target and key not in target.values():
            target[number] = key
    for number in sorted(numbers - set(target)):
        if 1 <= number <= len(numbering) and numbering[number - 1].key not in target.values():
            target[number] = numbering[number - 1].key
    for number in sorted(numbers - set(target)):
        target[number] = f"new-{number}"
    return target


def _follow_moves(
    prior: NoteAgendasDto, got: dict[Tsid, int | None], target: dict[int, _Target]
) -> dict[_Target, _Target | None]:
    moved: dict[_Target, Counter[_Target | None]] = {}
    for proposal, number in got.items():
        before = prior.agenda_of(proposal)
        if before is not None:
            after = None if number is None else target.get(number)
            moved.setdefault(before.key, Counter())[after] += 1
    return {key: counts.most_common(1)[0][0] for key, counts in moved.items()}


def _agendas(
    prior: NoteAgendasDto,
    by_number: dict[int, SettledAgendaDto],
    target: dict[int, _Target],
    members: dict[Tsid, _Target | None],
) -> tuple[AgendaDto, ...]:
    """직전 안건을 먼저, 새 안건을 뒤에 둡니다. 소속이 없어진 안건은 지웁니다."""
    settled = {target[n]: a for n, a in by_number.items()}
    before = {a.key: a for a in prior.agendas}
    out = [_carry_agenda(old, settled.get(key), members) for key, old in before.items()]
    out += [_create_agenda(key, new, members) for key, new in settled.items() if key not in before]
    return tuple(a for a in out if a.proposal_ids)


def _carry_agenda(
    old: AgendaDto, new: SettledAgendaDto | None, members: dict[Tsid, _Target | None]
) -> AgendaDto:
    """이어 쓰는 안건입니다. id 를 지키고 제목·완료는 새 답이 있으면 그것으로 바꿉니다."""
    return AgendaDto(
        agenda_id=old.agenda_id,
        ref=old.ref,
        title=new.title if new is not None else old.title,
        completed=new.completed if new is not None else old.completed,
        proposal_ids=_members_of(old.key, members),
    )


def _create_agenda(
    key: _Target, new: SettledAgendaDto, members: dict[Tsid, _Target | None]
) -> AgendaDto:
    """새 안건입니다. server 가 id 를 매기기 전까지 임시 참조로 부릅니다."""
    return AgendaDto(
        agenda_id=None,
        ref=str(key),
        title=new.title,
        completed=new.completed,
        proposal_ids=_members_of(key, members),
    )


def _members_of(key: _Target, members: dict[Tsid, _Target | None]) -> tuple[Tsid, ...]:
    return tuple(p for p, k in members.items() if k == key)
