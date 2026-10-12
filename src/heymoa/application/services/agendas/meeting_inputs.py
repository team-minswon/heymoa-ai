"""회의 뒤 확정에 넣을 명제·전사를 회의 분석 입력에서 만듭니다."""

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["build_settle_proposals", "build_settle_transcript"]


def build_settle_transcript(inputs: MeetingInputDto) -> tuple[tuple[int, str, str], ...]:
    names = _speaker_names(inputs)
    return tuple(
        (u.sequence, names.get(u.speaker_id or "", ""), u.text)
        for u in sorted(inputs.utterances, key=lambda u: u.sequence)
    )


def build_settle_proposals(inputs: MeetingInputDto) -> tuple[SettleProposalDto, ...]:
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
