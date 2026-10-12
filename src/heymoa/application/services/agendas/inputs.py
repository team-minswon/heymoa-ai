"""확정 호출에 무엇을 넣을지 정합니다. 새로 확정과 증분 확정 두 가지이고, 고르는 규칙은 `build_settle_request` 하나입니다."""

from collections.abc import Sequence

from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.agendas import AgendaSettlePolicy

__all__ = ["build_fresh_request", "build_incremental_request", "build_settle_request"]


def build_settle_request(
    prior: NoteAgendasDto, proposals: Sequence[SettleProposalDto], policy: AgendaSettlePolicy
) -> tuple[SettleRequestDto, tuple[AgendaDto, ...]]:
    """회의 중이든 회의 뒤든 같은 규칙으로 입력을 고릅니다. 명제가 적으면 새로, 많아지면 직전 결과에서 잇습니다.

    Returns:
        요청과, 요청의 안건 번호 1… 이 가리키는 출발점 안건입니다.
    """
    if len(proposals) < policy.fresh_until_proposals:
        return build_fresh_request(proposals)
    return build_incremental_request(prior, proposals, policy.representatives)


def build_fresh_request(
    proposals: Sequence[SettleProposalDto],
) -> tuple[SettleRequestDto, tuple[AgendaDto, ...]]:
    """명제 전부를 출발점 없이 넣습니다.

    직전 소속을 출발점으로 주면 회의 초반에 잘게 쪼갠 결이 끝까지 남아서, 명제가 적을 때는 새로 확정합니다.
    직전 안건 id 는 결과를 풀 때 소속 겹침으로 잇습니다.
    """
    request = SettleRequestDto(
        proposals=tuple(sorted(proposals, key=lambda p: p.last_sequence)),
        prior_titles=(),
        prior_members=(),
    )
    return request, ()


def build_incremental_request(
    prior: NoteAgendasDto, proposals: Sequence[SettleProposalDto], representatives: int
) -> tuple[SettleRequestDto, tuple[AgendaDto, ...]]:
    """안건마다 최근 소속 명제 몇 개와 소속 없는 명제만 넣고, 직전 안건과 대표의 소속을 출발점으로 줍니다.

    입력이 회의 길이와 거의 무관해집니다. 보내지 않은 명제는 결과를 풀 때 직전 소속을 잇습니다.
    """
    by_id = {p.id: p for p in proposals}
    reps = _representatives(prior, by_id, representatives)
    unassigned = [p for p in proposals if prior.agenda_of(p.id) is None]
    sent = sorted([by_id[p] for p in reps] + unassigned, key=lambda p: p.last_sequence)
    request = SettleRequestDto(
        proposals=tuple(sent),
        prior_titles=tuple((a.title, a.completed) for a in prior.agendas),
        prior_members=tuple((p.id, reps[p.id]) for p in sent if p.id in reps),
    )
    return request, prior.agendas


def _representatives(
    prior: NoteAgendasDto, by_id: dict[Tsid, SettleProposalDto], count: int
) -> dict[Tsid, int]:
    """안건마다 마지막 근거가 가장 늦은 소속 명제 `count` 개와 그 안건 번호(1 부터)입니다."""
    reps: dict[Tsid, int] = {}
    for number, agenda in enumerate(prior.agendas, start=1):
        members = sorted(
            (by_id[p] for p in agenda.proposal_ids if p in by_id), key=lambda p: p.last_sequence
        )
        reps |= {p.id: number for p in members[max(0, len(members) - count) :]}
    return reps
