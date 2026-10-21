"""안건 핵심과 회의 정리에 모델이 받는 입력입니다. 연결 판정 결과는 싣지 않습니다."""

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.prose import MeetingOverviewInputDto

__all__ = ["render_agenda_prose", "render_meeting_overview"]


def render_agenda_prose(inputs: AgendaReadingInputDto) -> str:
    sequences = {item.id: item.sequence for item in inputs.meeting.utterances}
    lines = ["[명제]"]
    lines.extend(
        f"P{number} ({proposal.kind.value}) {proposal.content}  근거 발화 "
        f"{sorted(sequences[citation.segment_id] for citation in proposal.citations)}"
        for number, proposal in enumerate(inputs.proposals, 1)
    )
    cited = {
        citation.segment_id for proposal in inputs.proposals for citation in proposal.citations
    }
    names = {speaker.id: speaker.name for speaker in inputs.meeting.speakers}
    lines.append("[근거 발화]")
    lines.extend(
        f"#{utterance.sequence} {names.get(utterance.speaker_id or '') or '?'}: {utterance.text}"
        for utterance in sorted(inputs.meeting.utterances, key=lambda item: item.sequence)
        if utterance.id in cited
    )
    return "\n".join(lines)


def render_meeting_overview(inputs: MeetingOverviewInputDto) -> str:
    lines = ["[안건]"]
    for agenda in inputs.agendas:
        lines.append(f"T{agenda.ordinal} {agenda.title}")
        if agenda.summary:
            lines.append(agenda.summary)
    lines.append("[결정·할 일]")
    for agenda in inputs.agendas:
        lines.extend(
            f"T{agenda.ordinal} ({item.kind.value}) {item.content}" for item in agenda.decisions
        )
    lines.append("[열린 질문·이슈]")
    for agenda in inputs.agendas:
        lines.extend(
            f"T{agenda.ordinal} ({item.kind.value}) {item.content}" for item in agenda.open_items
        )
    return "\n".join(lines)
