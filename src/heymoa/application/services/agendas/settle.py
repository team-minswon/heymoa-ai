"""안건 확정 한 번입니다. 회의 중 일꾼과 회의 뒤 요약 그래프가 같은 이 두 함수를 부릅니다."""

from collections.abc import Sequence

from heymoa.application.dto.agendas import NoteAgendasDto, SettleProposalDto
from heymoa.application.interfaces.agendas import AgendaSettler
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.inputs import (
    build_fresh_request,
    build_incremental_request,
)
from heymoa.application.services.agendas.resolve import resolve_answer

__all__ = ["settle_after_meeting", "settle_during_meeting"]


async def settle_during_meeting(
    prior: NoteAgendasDto,
    proposals: Sequence[SettleProposalDto],
    as_of_sequence: int,
    settler: AgendaSettler,
    policy: AgendaSettlePolicy,
    run_key: str,
) -> NoteAgendasDto | None:
    """회의 중 확정입니다. 명제가 적으면 새로, 많아지면 직전 결과에서 이어 확정합니다.

    Returns:
        확정한 안건 묶음. 확정이 빈 답으로 끝나면 None 이고 부르는 쪽은 직전 묶음을 그대로 둡니다.
    """
    if not proposals:
        return None
    if len(proposals) < policy.fresh_until_proposals:
        request, numbering = build_fresh_request(prior, proposals, None)
    else:
        request, numbering = build_incremental_request(prior, proposals, policy.representatives)
    answer = await settler.settle(request, run_key)
    if answer is None:
        return None
    ids = [p.id for p in proposals]
    return resolve_answer(prior, numbering, request, answer, ids, as_of_sequence)


async def settle_after_meeting(
    prior: NoteAgendasDto,
    proposals: Sequence[SettleProposalDto],
    transcript: tuple[tuple[int, str, str], ...],
    as_of_sequence: int,
    settler: AgendaSettler,
    run_key: str,
) -> NoteAgendasDto | None:
    """회의 뒤 확정입니다. 전사와 명제 전부로 새로 확정하고, 이어지는 안건은 직전 id 를 잇습니다."""
    if not proposals:
        return None
    request, numbering = build_fresh_request(prior, proposals, transcript)
    answer = await settler.settle(request, run_key)
    if answer is None:
        return None
    ids = [p.id for p in proposals]
    return resolve_answer(prior, numbering, request, answer, ids, as_of_sequence)
