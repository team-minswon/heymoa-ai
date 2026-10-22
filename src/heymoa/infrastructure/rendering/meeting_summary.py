"""안건 핵심과 회의 정리에 모델이 받는 입력입니다. 연결 판정 결과는 싣지 않습니다."""

from collections.abc import Mapping
from dataclasses import dataclass, fields

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.prose import MeetingOverviewInputDto
from heymoa.domain.value_objects.language import Language

__all__ = ["SummaryPhrases", "render_agenda_prose", "render_meeting_overview"]


@dataclass(frozen=True, slots=True)
class SummaryPhrases:
    """회의 뒤 요약 경로가 언어마다 고르는 것입니다. 문구는 `policies/phrases/<언어>.yml` 에서 읽습니다."""

    language: Language
    """회의 언어입니다. 요약 본문에서 이 언어와 다른 문자 체계의 문장을 지웁니다."""

    proposals: str
    evidence_inline: str
    evidence: str
    agendas: str
    conclusions: str
    open_items: str
    untitled_agenda: str
    """고를 제목이 없는 안건의 제목입니다. `{n}` 에 안건 순번이 들어갑니다."""

    @staticmethod
    def names() -> tuple[str, ...]:
        """문구 파일에서 읽는 이름입니다. 언어를 뺀 필드 순서와 같습니다."""
        return tuple(f"summary/{field.name}" for field in fields(SummaryPhrases)[1:])

    @classmethod
    def from_phrases(cls, phrases: Mapping[str, str], language: Language) -> "SummaryPhrases":
        """Raises:
        KeyError: 그 언어의 문구 파일에 요약 문구가 빠졌습니다. 조립할 때 멈춥니다.
        """
        return cls(language, *(phrases[name] for name in cls.names()))

    def untitled(self, ordinal: int) -> str:
        return self.untitled_agenda.format(n=ordinal)


def render_agenda_prose(inputs: AgendaReadingInputDto, phrases: SummaryPhrases) -> str:
    sequences = {item.id: item.sequence for item in inputs.meeting.utterances}
    lines = [phrases.proposals]
    lines.extend(
        f"P{number} ({proposal.kind.value}) {proposal.content}  {phrases.evidence_inline} "
        f"{sorted(sequences[citation.segment_id] for citation in proposal.citations)}"
        for number, proposal in enumerate(inputs.proposals, 1)
    )
    cited = {
        citation.segment_id for proposal in inputs.proposals for citation in proposal.citations
    }
    names = {speaker.id: speaker.name for speaker in inputs.meeting.speakers}
    lines.append(phrases.evidence)
    lines.extend(
        f"#{utterance.sequence} {names.get(utterance.speaker_id or '') or '?'}: {utterance.text}"
        for utterance in sorted(inputs.meeting.utterances, key=lambda item: item.sequence)
        if utterance.id in cited
    )
    return "\n".join(lines)


def render_meeting_overview(inputs: MeetingOverviewInputDto, phrases: SummaryPhrases) -> str:
    lines = [phrases.agendas]
    for agenda in inputs.agendas:
        lines.append(f"T{agenda.ordinal} {agenda.title}")
        if agenda.summary:
            lines.append(agenda.summary)
    lines.append(phrases.conclusions)
    for agenda in inputs.agendas:
        lines.extend(
            f"T{agenda.ordinal} ({item.kind.value}) {item.content}" for item in agenda.decisions
        )
    lines.append(phrases.open_items)
    for agenda in inputs.agendas:
        lines.extend(
            f"T{agenda.ordinal} ({item.kind.value}) {item.content}" for item in agenda.open_items
        )
    return "\n".join(lines)
