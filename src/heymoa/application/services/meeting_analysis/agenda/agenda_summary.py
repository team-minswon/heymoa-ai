"""안건 해석과 결정 종합의 결과로 회의 요약을 조립합니다. 모델 호출은 없습니다.

안건 하나가 요약 안건 하나이고 제목은 안건 제목입니다. 결정 종합이 회의의 한 줄 요약과 결정이 되고, 종합이
없으면 결론이 가장 많은 안건의 제목과 안건마다의 첫 결론으로 채웁니다. 실행 순서(경계 → 해석·종합 →
조립)는 이 함수들을 부르는 쪽이 갖습니다.
"""

from collections.abc import Sequence
from dataclasses import replace

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, ProposalTimeline
from heymoa.application.dto.meeting_analysis.summary import (
    AgendaSectionDto,
    SummaryResultDto,
    SummarySentenceDto,
)
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import (
    AgendaReading,
    LeadSynthesis,
    display_text,
)
from heymoa.domain.value_objects.meeting_summary import CONCLUSION_KINDS
from heymoa.domain.value_objects.proposal import ProposalStatus

__all__ = ["build_summary"]

_FALLBACK_TOPIC_CHARACTERS = 30
"""모델 제목이 없을 때 안건 첫 명제에서 잘라 쓰는 길이입니다. 경계 프롬프트의 제목 길이(20자 안팎)에 맞춥니다."""


def build_summary(
    inputs: MeetingInputDto,
    agendas: Agendas,
    readings: Sequence[AgendaReading],
    synthesis: LeadSynthesis | None,
    policy: AgendaSummaryPolicy,
) -> SummaryResultDto:
    """안건마다 해석을 요약 안건 하나로 합치고 회의 전체의 한 줄 요약과 결정을 채웁니다.

    Args:
        readings: 처리 단위 순서의 해석입니다. 실패한 단위는 대체 결과입니다.
        synthesis: 결정 종합입니다. 실패했거나 부르지 않았으면 None 입니다.
    """
    if not agendas.segments:
        if synthesis is None:
            return SummaryResultDto(None, (), ())
        return SummaryResultDto(
            synthesis.headline or None, synthesis.decisions[: policy.max_lead_decisions], ()
        )
    pieces = _by_agenda(agendas, _drop_answered_open(inputs, readings))
    decisions = _decisions(agendas.timeline, pieces, synthesis, policy)
    lines = synthesis.agenda_lines if synthesis is not None else {}
    sections = tuple(
        _section(agendas, ordinal, agenda_pieces, decisions, lines.get(ordinal))
        for ordinal, agenda_pieces in enumerate(pieces, 1)
    )
    return SummaryResultDto(_headline(agendas, sections, synthesis), decisions, sections)


def _drop_answered_open(
    inputs: MeetingInputDto, readings: Sequence[AgendaReading]
) -> tuple[AgendaReading, ...]:
    """회의 어디선가 답이 나온 명제만 가리키는 미결 문장을 뺍니다.

    답은 결론 문장의 근거와 원장이 표시한 해결(`resolves`)·닫힘입니다.
    """
    answered = (
        {ref for r in readings for s in r.conclusions for ref in s.proposals}
        | {p.resolves for p in inputs.current_items if p.resolves is not None}
        | {p.reference for p in inputs.current_items if p.status is not ProposalStatus.OPEN}
    )
    return tuple(
        replace(r, open_items=tuple(s for s in r.open_items if not set(s.proposals) <= answered))
        for r in readings
    )


def _by_agenda(
    agendas: Agendas, readings: tuple[AgendaReading, ...]
) -> tuple[tuple[AgendaReading, ...], ...]:
    """처리 단위 순서의 해석을 안건마다 묶습니다. 안건 순서입니다."""
    grouped: list[list[AgendaReading]] = [[] for _ in agendas.segments]
    for unit, reading in zip(agendas.units, readings, strict=True):
        grouped[unit.agenda - 1].append(reading)
    return tuple(tuple(pieces) for pieces in grouped)


def _decisions(
    timeline: ProposalTimeline,
    pieces: tuple[tuple[AgendaReading, ...], ...],
    synthesis: LeadSynthesis | None,
    policy: AgendaSummaryPolicy,
) -> tuple[SummarySentenceDto, ...]:
    """종합의 결정을 상한까지 씁니다. 종합이 없으면 안건마다 근거를 가장 늦게 다룬 결론을 안건 순으로 씁니다."""
    cap = policy.max_lead_decisions
    if synthesis is not None:
        return synthesis.decisions[:cap]
    latest = (
        max(conclusions, key=lambda s: timeline.last_key(s.proposals))
        for agenda_pieces in pieces
        if (conclusions := [s for r in agenda_pieces for s in r.conclusions])
    )
    return tuple(latest)[:cap]


def _section(
    agendas: Agendas,
    ordinal: int,
    pieces: tuple[AgendaReading, ...],
    decisions: tuple[SummarySentenceDto, ...],
    line: str | None,
) -> AgendaSectionDto:
    """안건의 조각 해석을 요약 안건 하나로 합칩니다.

    결정 문장 하나가 이미 말한 명제만 가리키는 결론 문장은 안건에서 뺍니다. 한 결정이 결정과 안건 결론에 두 번
    찍히지 않게 하려는 것이고, 빼면 안건에 문장이 하나도 남지 않으면 그대로 둡니다.
    """
    segment = agendas.segments[ordinal - 1]
    description = tuple(s for r in pieces for s in r.description)
    conclusions = tuple(s for r in pieces for s in r.conclusions)
    open_items = tuple(s for r in pieces for s in r.open_items)
    said = [frozenset(s.proposals) for s in decisions]
    fresh = tuple(s for s in conclusions if not any(set(s.proposals) <= d for d in said))
    if fresh or description or open_items:
        conclusions = fresh
    return AgendaSectionDto(
        ordinal,
        segment.agenda_id,
        segment.ref,
        _title(agendas, ordinal, pieces),
        segment.completed,
        segment.proposals,
        description,
        conclusions,
        open_items,
        line,
    )


def _title(agendas: Agendas, ordinal: int, pieces: tuple[AgendaReading, ...]) -> str:
    """확정한 제목 → 첫 처리 단위의 해석 제목 → 안건 첫 명제 본문 앞부분 순으로 씁니다.

    확정이 제목을 정하면 요약은 제목을 바꾸지 않습니다. 해석 제목은 확정 대신 개수로 잘랐을 때만 씁니다.
    """
    segment = agendas.segments[ordinal - 1]
    for title in (segment.title, pieces[0].title if pieces else None):
        if title is not None and (shown := display_text(title)):
            return shown
    content = agendas.proposals[segment.proposals[0]].content
    return content[:_FALLBACK_TOPIC_CHARACTERS].strip()


def _headline(
    agendas: Agendas,
    sections: tuple[AgendaSectionDto, ...],
    synthesis: LeadSynthesis | None,
) -> str:
    """종합의 한 줄 요약을 씁니다. 없으면 결정·할 일 명제가 가장 많은 안건의 제목입니다."""
    if synthesis is not None and synthesis.headline:
        return synthesis.headline

    def weight(section: AgendaSectionDto) -> tuple[int, int]:
        kinds = (agendas.proposals[ref].kind for ref in section.members)
        return sum(kind in CONCLUSION_KINDS for kind in kinds), -section.ordinal

    return max(sections, key=weight).title
