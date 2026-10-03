"""안건 해석과 결정 종합의 결과로 회의 요약을 조립합니다. 모델 호출은 없습니다.

안건 하나가 단락 하나이고 주제는 안건 제목입니다. 결정 종합의 근거 명제는 그 명제가 속한 안건 순번으로
옮겨 headline·lead 를 채웁니다. 종합이 없으면 안건 제목과 해석 결론으로 채웁니다. 실행 순서(경계 →
해석·종합 → 조립)는 이 함수들을 부르는 쪽이 갖습니다.
"""

from collections.abc import Sequence
from dataclasses import replace

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.result import MeetingRelationDto
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentenceDto,
    ClusterSetDto,
    MeetingClusterDto,
    SummaryParagraphDto,
    SummaryResultDto,
)
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import (
    AgendaReading,
    LeadSynthesis,
    display_text,
)
from heymoa.application.services.meeting_analysis.agenda.agendas import Agendas
from heymoa.application.services.meeting_analysis.agenda.skeleton import build_skeleton
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalStatus

__all__ = ["build_summary"]

_FALLBACK_TOPIC_CHARACTERS = 30
"""모델 제목이 없을 때 안건 첫 명제에서 잘라 쓰는 길이입니다. 경계 프롬프트의 제목 길이(20자 안팎)에 맞춥니다."""

_ANSWERING = frozenset({MeetingRelationKind.ADDRESSES, MeetingRelationKind.EXPLAINS})
"""도착 명제에 답이 나왔다고 보는 관계입니다. 대응(결정·할 일·답)이 현안·질문에 들어오면 답이 나온 것입니다."""


def build_summary(
    inputs: MeetingInputDto,
    relations: Sequence[MeetingRelationDto],
    agendas: Agendas,
    readings: Sequence[AgendaReading],
    synthesis: LeadSynthesis | None,
    policy: AgendaSummaryPolicy,
) -> SummaryResultDto:
    """안건마다 해석을 단락 하나로 합치고 도입을 채웁니다. 안건이 없으면 빈 요약입니다.

    Args:
        relations: 같은 run 의 RELATIONS 결과입니다. 관계 해석을 끄면 비웁니다.
        readings: 처리 단위 순서의 해석입니다. 실패한 단위는 대체 결과입니다.
        synthesis: 결정 종합입니다. 실패했거나 부르지 않았으면 None 입니다.
    """
    if not agendas.clustering.clusters:
        return SummaryResultDto(ClusterSetDto(()), None, (), ())
    kept = _drop_answered_open(inputs, relations, readings)
    led = _lead_proposals(synthesis, policy)
    paragraphs = tuple(
        _paragraph(inputs, agendas, cluster, kept, led) for cluster in agendas.clustering.clusters
    )
    headline, lead = _lead(agendas, paragraphs, kept, synthesis, policy)
    return SummaryResultDto(agendas.clustering, headline, lead, paragraphs)


def _drop_answered_open(
    inputs: MeetingInputDto,
    relations: Sequence[MeetingRelationDto],
    readings: Sequence[AgendaReading],
) -> tuple[AgendaReading, ...]:
    """회의 어디선가 답이 나온 명제만 가리키는 미결 문장을 뺍니다.

    답은 결론 문장의 근거, 원장이 표시한 해결(`resolves`)과 닫힘, 대응·설명 관계의 도착입니다.
    """
    answered = (
        {ref for r in readings for s in r.conclusions for ref in s.proposals}
        | {p.resolves for p in inputs.current_items if p.resolves is not None}
        | {p.reference for p in inputs.current_items if p.status is not ProposalStatus.OPEN}
        | {r.target for r in relations if r.kind in _ANSWERING}
    )
    return tuple(
        replace(r, open_items=tuple(s for s in r.open_items if not set(s.proposals) <= answered))
        for r in readings
    )


def _lead_proposals(
    synthesis: LeadSynthesis | None, policy: AgendaSummaryPolicy
) -> tuple[frozenset[ProposalReferenceDto], ...]:
    """도입에 실리는 결정 문장마다 근거로 쓴 명제입니다. 종합이 없으면 비어 있습니다."""
    if synthesis is None:
        return ()
    return tuple(frozenset(s.proposals) for s in synthesis.decisions[: policy.max_lead_decisions])


def _paragraph(
    inputs: MeetingInputDto,
    agendas: Agendas,
    cluster: MeetingClusterDto,
    readings: tuple[AgendaReading, ...],
    led: tuple[frozenset[ProposalReferenceDto], ...],
) -> SummaryParagraphDto:
    """안건의 조각 해석을 단락 하나로 합칩니다. 골격과 미결 참조는 코드가 채웁니다.

    도입 문장 하나가 이미 말한 명제만 가리키는 결론 문장은 단락에서 뺍니다. 한 결정이 도입과 안건 결론에 두 번
    찍히지 않게 하려는 것이고, 빼면 단락이 비는 안건은 그대로 둡니다.
    """
    pieces = _pieces(agendas, readings, cluster.ordinal)
    skeleton = build_skeleton(inputs, cluster)
    repeated = {
        s for r in pieces for s in r.conclusions if any(set(s.proposals) <= lead for lead in led)
    }
    sentences = tuple(s for r in pieces for s in r.sentences if s not in repeated) or tuple(
        s for r in pieces for s in r.sentences
    )
    return SummaryParagraphDto(
        cluster.ordinal,
        _topic(inputs, agendas, cluster.ordinal, pieces[0]),
        skeleton.slots,
        sentences,
        skeleton.open,
    )


def _pieces(
    agendas: Agendas, readings: tuple[AgendaReading, ...], ordinal: int
) -> list[AgendaReading]:
    return [r for u, r in zip(agendas.units, readings, strict=True) if u.agenda == ordinal]


def _topic(inputs: MeetingInputDto, agendas: Agendas, ordinal: int, first: AgendaReading) -> str:
    """안건 제목 → 첫 처리 단위의 해석 제목 → 안건 첫 명제 본문 앞부분 순으로 씁니다."""
    for title in (agendas.titles[ordinal - 1], first.title):
        if title is not None and (shown := display_text(title)):
            return shown
    head = next(u for u in agendas.units if u.agenda == ordinal).proposals[0]
    content = next(p.content for p in inputs.current_items if p.reference == head)
    return content[:_FALLBACK_TOPIC_CHARACTERS].strip()


def _lead(
    agendas: Agendas,
    paragraphs: tuple[SummaryParagraphDto, ...],
    readings: tuple[AgendaReading, ...],
    synthesis: LeadSynthesis | None,
    policy: AgendaSummaryPolicy,
) -> tuple[ClusterSentenceDto, tuple[ClusterSentenceDto, ...]]:
    """종합이 있으면 그 결정을 안건 순번으로 옮기고, 없으면 안건 제목과 해석 결론으로 채웁니다."""
    cap = policy.max_lead_decisions
    agenda_of = {ref: u.agenda for u in agendas.units for ref in u.proposals}
    if synthesis is None:
        lead = _fallback_lead(agendas, readings, cap)
    else:
        lead = tuple(
            ClusterSentenceDto(s.text, tuple(dict.fromkeys(agenda_of[r] for r in s.proposals)))
            for s in synthesis.decisions[:cap]
        )
    busiest = max(agendas.clustering.clusters, key=lambda c: (c.signals.conclusions, -c.ordinal))
    if synthesis is not None and synthesis.headline:
        covered = tuple(dict.fromkeys(o for s in lead for o in s.clusters))
        return ClusterSentenceDto(synthesis.headline, covered or (busiest.ordinal,)), lead
    return ClusterSentenceDto(paragraphs[busiest.ordinal - 1].topic, (busiest.ordinal,)), lead


def _fallback_lead(
    agendas: Agendas, readings: tuple[AgendaReading, ...], cap: int
) -> tuple[ClusterSentenceDto, ...]:
    """안건마다 해석의 첫 결론을 안건 순으로 싣습니다."""
    firsts = (
        (cluster.ordinal, conclusions[0].text)
        for cluster in agendas.clustering.clusters
        if (
            conclusions := [
                s for r in _pieces(agendas, readings, cluster.ordinal) for s in r.conclusions
            ]
        )
    )
    return tuple(ClusterSentenceDto(text, (ordinal,)) for ordinal, text in firsts if text)[:cap]
