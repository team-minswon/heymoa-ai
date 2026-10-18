"""회의 뒤 마지막 확정입니다. 회의 중 확정과 같은 규칙으로, 회의 끝까지 남은 명제를 직전 안건 행에 붙입니다.

회의 뒤 분석은 실시간 lane 이 final 뒤 남은 전사까지 명제로 처리한 뒤 시작하므로, 여기서 한 번이면 회의
끝부분까지 안건이 정해집니다. server 안건 행은 쓰지 않고 SUMMARY callback 이 이 결과로 행을 교체합니다.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

from heymoa.application.dto.agendas import NoteAgendasDto, SettleProposalDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaSettler, NoteAgendas
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.inputs import build_settle_request
from heymoa.application.services.agendas.resolve import to_note_agendas
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["MeetingAgendaSettlement", "covers_sequence"]


class MeetingAgendaSettlement:
    def __init__(
        self,
        agendas: NoteAgendas,
        settler: AgendaSettler,
        policy: AgendaSettlePolicy,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._agendas = agendas
        self._settler = settler
        self._policy = policy
        self._sleep = sleep
        self._monotonic = monotonic

    async def load_prior(self, note_id: Tsid) -> NoteAgendasDto:
        """회의 중 마지막 확정입니다. 회의 뒤 확정의 출발점이자 실패했을 때 물러설 자리입니다."""
        return await self._agendas.load_agendas(note_id)

    async def wait_prior(self, note_id: Tsid, as_of_sequence: int) -> NoteAgendasDto:
        """실시간의 끝 마무리가 회의 끝까지 반영하기를 정책 시간만큼 기다린 출발점입니다.

        반영되면 `settle_agendas` 가 호출 없이 그 행을 씁니다. 시간 안에 안 오면 그때의 행을 돌려줍니다.
        회의 중 확정이 한 번도 없었던 회의(실시간을 타지 않은 회의)는 끝 마무리도 오지 않아 기다리지 않습니다.
        """
        deadline = self._monotonic() + self._policy.handoff_wait_seconds
        prior = await self.load_prior(note_id)
        live = prior.as_of_sequence is not None
        while live and not covers_sequence(prior, as_of_sequence) and self._monotonic() < deadline:
            await self._sleep(min(self._policy.poll_seconds, deadline - self._monotonic()))
            prior = await self.load_prior(note_id)
        return prior

    async def settle_agendas(
        self, prior: NoteAgendasDto, inputs: MeetingInputDto, as_of_sequence: int, run_key: str
    ) -> NoteAgendasDto | None:
        """회의 끝까지 남은 명제를 붙입니다. 직전 행이 이미 회의 끝까지 반영했으면 부르지 않고 그 행입니다.

        Returns:
            확정한 안건 묶음. 명제가 없거나 빈 답으로 끝나면 None 입니다.
        """
        if covers_sequence(prior, as_of_sequence):
            return prior
        proposals = _proposals(inputs)
        if not proposals:
            return None
        request, numbering = build_settle_request(prior, proposals, self._policy)
        answer = await self._settler.settle_agendas(request, run_key)
        if answer is None:
            return None
        ids = [p.id for p in proposals]
        return to_note_agendas(prior, numbering, request, answer, ids, as_of_sequence)


def _proposals(inputs: MeetingInputDto) -> tuple[SettleProposalDto, ...]:
    """인용 발화가 있는 명제만 넣습니다. 옛 실시간 안건 명제(`AGENDA`)는 넣지 않습니다."""
    names = _speaker_names(inputs)
    utterances = {u.id: u for u in inputs.utterances}
    out = []
    for proposal in inputs.current_items:
        cited = [utterances[c.segment_id] for c in proposal.citations if c.segment_id in utterances]
        if proposal.kind is ProposalKind.AGENDA or not cited:
            continue
        last = max(cited, key=lambda u: u.sequence)
        out.append(
            SettleProposalDto(
                id=proposal.reference.id,
                kind=proposal.kind,
                content=proposal.content,
                evidence_sequences=tuple(sorted({u.sequence for u in cited})),
                speaker=names.get(last.speaker_id or "", ""),
                evidence_text=last.text,
            )
        )
    return tuple(out)


def _speaker_names(inputs: MeetingInputDto) -> dict[str, str]:
    return {s.id: s.name or s.id for s in inputs.speakers}


def covers_sequence(prior: NoteAgendasDto, as_of_sequence: int) -> bool:
    return prior.as_of_sequence is not None and prior.as_of_sequence >= as_of_sequence
