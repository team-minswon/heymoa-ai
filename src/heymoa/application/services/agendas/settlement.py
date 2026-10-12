"""안건 확정 한 번입니다. 회의 중 일꾼과 회의 뒤 요약 그래프가 같은 이 클래스를 씁니다.

공통인 것은 입력 조립(`inputs`)·호출·답 풀기(`resolve`)이고, 쓰는 자리마다 다른 것은 둘뿐입니다.
호출 사양(회의 중 live · 회의 뒤 final)은 인스턴스마다 다른 `AgendaSettler` 로, 입력 방식(새로 · 증분 · 전사 포함)은
메서드로 가릅니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.application.interfaces.agendas import AgendaSettler
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.inputs import (
    build_fresh_request,
    build_incremental_request,
)
from heymoa.application.services.agendas.resolve import to_note_agendas

__all__ = ["AgendaSettlement"]


class AgendaSettlement:
    def __init__(self, settler: AgendaSettler, policy: AgendaSettlePolicy) -> None:
        self._settler = settler
        self._policy = policy

    async def settle_during_meeting(
        self,
        prior: NoteAgendasDto,
        proposals: Sequence[SettleProposalDto],
        as_of_sequence: int,
        run_key: str,
    ) -> NoteAgendasDto | None:
        """회의 중 확정입니다. 명제가 적으면 새로, 많아지면 직전 결과에서 이어 확정합니다.

        Returns:
            확정한 안건 묶음. 명제가 없거나 빈 답으로 끝나면 None 이고 부르는 쪽은 직전 묶음을 그대로 둡니다.
        """
        if not proposals:
            return None
        if len(proposals) < self._policy.fresh_until_proposals:
            request, numbering = build_fresh_request(proposals, None)
        else:
            request, numbering = build_incremental_request(
                prior, proposals, self._policy.representatives
            )
        return await self._settle_request(
            prior, proposals, request, numbering, as_of_sequence, run_key
        )

    async def settle_after_meeting(
        self,
        prior: NoteAgendasDto,
        proposals: Sequence[SettleProposalDto],
        transcript: tuple[tuple[int, str, str], ...],
        as_of_sequence: int,
        run_key: str,
    ) -> NoteAgendasDto | None:
        """회의 뒤 확정입니다. 전사와 명제 전부로 새로 확정하고, 이어지는 안건은 직전 id 를 잇습니다."""
        if not proposals:
            return None
        request, numbering = build_fresh_request(proposals, transcript)
        return await self._settle_request(
            prior, proposals, request, numbering, as_of_sequence, run_key
        )

    async def _settle_request(
        self,
        prior: NoteAgendasDto,
        proposals: Sequence[SettleProposalDto],
        request: SettleRequestDto,
        numbering: tuple[AgendaDto, ...],
        as_of_sequence: int,
        run_key: str,
    ) -> NoteAgendasDto | None:
        answer = await self._settler.settle_agendas(request, run_key)
        if answer is None:
            return None
        ids = [p.id for p in proposals]
        return to_note_agendas(prior, numbering, request, answer, ids, as_of_sequence)
