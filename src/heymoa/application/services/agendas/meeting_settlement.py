"""회의 뒤 확정 한 번입니다. 회의 분석 입력의 명제 전부와 전사 전체로 새로 확정하고, 이어지는 안건은 직전 id 를 잇습니다.

server 안건 행은 쓰지 않습니다. 회의 뒤 요약 callback 이 확정 결과로 행을 교체합니다.
"""

from heymoa.application.dto.agendas import NoteAgendasDto, SettleProposalDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaSettler, NoteAgendas
from heymoa.application.services.agendas.inputs import build_transcript_request
from heymoa.application.services.agendas.resolve import to_note_agendas
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["MeetingAgendaSettlement"]


class MeetingAgendaSettlement:
    def __init__(self, agendas: NoteAgendas, settler: AgendaSettler) -> None:
        self._agendas = agendas
        self._settler = settler

    async def load_prior(self, note_id: Tsid) -> NoteAgendasDto:
        """회의 중 마지막 확정입니다. 회의 뒤 확정이 id 를 잇는 출발점이자 실패했을 때 물러설 자리입니다."""
        return await self._agendas.load_agendas(note_id)

    async def settle_agendas(
        self, prior: NoteAgendasDto, inputs: MeetingInputDto, as_of_sequence: int, run_key: str
    ) -> NoteAgendasDto | None:
        """회의 뒤 확정입니다.

        Returns:
            확정한 안건 묶음. 명제가 없거나 빈 답으로 끝나면 None 입니다.
        """
        proposals = _proposals(inputs)
        if not proposals:
            return None
        request, numbering = build_transcript_request(proposals, _transcript(inputs))
        answer = await self._settler.settle_agendas(request, run_key)
        if answer is None:
            return None
        ids = [p.id for p in proposals]
        return to_note_agendas(prior, numbering, request, answer, ids, as_of_sequence)


def _transcript(inputs: MeetingInputDto) -> tuple[tuple[int, str, str], ...]:
    names = _speaker_names(inputs)
    return tuple(
        (u.sequence, names.get(u.speaker_id or "", ""), u.text)
        for u in sorted(inputs.utterances, key=lambda u: u.sequence)
    )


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
