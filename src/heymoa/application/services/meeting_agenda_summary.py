"""안건 경계로 나눈 회의 요약을 조립합니다. 경계 호출 하나 → 안건 해석(처리 단위 병렬)과 결정 종합.

안건 하나가 단락 하나이고 주제는 안건 제목입니다. 결정 종합의 근거 명제는 그 명제가 속한 안건 순번으로
옮겨 headline·lead 를 채웁니다. 실패한 단위는 모델 없이 결정적으로 채우고 사유를 결과에 남겨, 대체
결과가 성공처럼 세지지 않게 합니다. 관측은 결과를 받은 호출자가 합니다.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial

from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentence,
    ClusterSet,
    MeetingCluster,
    SummaryParagraph,
    SummaryResult,
    SummarySentence,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import AgendaSummaryGenerator
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_agenda_readings import (
    AgendaReading,
    LeadSynthesis,
    display_text,
    fallback_reading,
    read_unit,
    segment_proposals,
    synthesize_lead,
)
from heymoa.application.services.meeting_agendas import Agendas, build_agendas, order_proposals
from heymoa.application.services.meeting_lead_candidates import (
    list_lead_items,
    select_lead_candidates,
)
from heymoa.application.services.meeting_skeleton import build_skeleton
from heymoa.application.services.meeting_units import Unit, UnitFailure, UnitOutcome, run_units
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalStatus

__all__ = ["AgendaSummary", "summarize_agendas"]

_FALLBACK_TOPIC_CHARACTERS = 30
"""모델 제목이 없을 때 안건 첫 명제에서 잘라 쓰는 길이입니다. 경계 프롬프트의 제목 길이(20자 안팎)에 맞춥니다."""

_ANSWERING = frozenset({MeetingRelationKind.RESOLVES, MeetingRelationKind.EXPLAINS})


# 아래 두 타입은 `summarize_agendas` 의 결과와 그 재료라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaSummary:
    result: SummaryResult
    segmentation: UnitFailure | None
    """안건 경계가 개수 경계로 대신된 사유입니다. 명제가 없어 부르지 않았으면 None 입니다."""
    readings: tuple[UnitFailure | None, ...]
    """처리 단위마다 해석이 대체 결과로 채워진 사유입니다."""
    synthesis: UnitFailure | None
    """결정 종합이 안건 제목과 결론으로 대신된 사유입니다. 도입 후보가 없어 부르지 않았으면 None 입니다."""
    split_conclusions: int
    """결론이 둘 이상의 처리 단위에서 나온 안건 수입니다. 단위끼리 서로를 못 보고 썼으므로 같은
    대상에 결론이 둘 남았을 수 있는 자리입니다."""


async def summarize_agendas(
    generator: AgendaSummaryGenerator,
    inputs: MeetingInput,
    relations: Sequence[MeetingRelation],
    policy: AgendaSummaryPolicy,
    run_id: Tsid,
) -> AgendaSummary:
    """안건 경계로 나눠 해석하고 결정을 종합해 요약을 만듭니다. 단위 실패는 결과를 막지 않습니다.

    Args:
        relations: 같은 run 의 RELATIONS 결과입니다. 관계 해석을 끄면 비웁니다.
    """
    ordered = order_proposals(inputs)
    if not ordered:
        return AgendaSummary(SummaryResult(ClusterSet(()), None, (), ()), None, (), None, 0)
    (segmented,) = await run_units(
        [Unit(partial(segment_proposals, generator, ordered, run_id), lambda: None)],
        max_concurrency=1,
        timeout_seconds=policy.unit_timeout_seconds,
    )
    agendas = build_agendas(inputs, segmented.value, policy, relations)
    readings, synthesized = await _read_and_synthesize(generator, inputs, agendas, policy, run_id)
    kept = _drop_answered_open(inputs, relations, [o.value for o in readings])
    paragraphs = tuple(
        _paragraph(inputs, agendas, cluster, kept) for cluster in agendas.clustering.clusters
    )
    headline, lead = _lead(agendas, paragraphs, kept, synthesized.value, policy)
    return AgendaSummary(
        SummaryResult(agendas.clustering, headline, lead, paragraphs),
        segmented.failure,
        tuple(o.failure for o in readings),
        synthesized.failure,
        _split_conclusions(agendas, kept),
    )


async def _read_and_synthesize(
    generator: AgendaSummaryGenerator,
    inputs: MeetingInput,
    agendas: Agendas,
    policy: AgendaSummaryPolicy,
    run_id: Tsid,
) -> tuple[tuple[UnitOutcome[AgendaReading], ...], UnitOutcome[LeadSynthesis | None]]:
    """종합을 해석과 동시에 돌리면 종합 자리 하나를 빼고 해석에 동시 실행 수를 나눕니다.

    동시 실행 수가 하나면 뺄 자리가 없어 종합을 해석 뒤에 돌립니다. 결론은 동시일 때처럼 싣지 않습니다.
    """
    proposals = {p.reference: p for p in inputs.current_items}
    units = [
        Unit(
            partial(read_unit, generator, inputs, agendas, proposals, unit, run_id),
            partial(fallback_reading, proposals, unit),
        )
        for unit in agendas.units
    ]
    candidates = (
        select_lead_candidates(inputs, agendas)
        if policy.screen_lead_candidates
        else list_lead_items(inputs, agendas)
    )
    synthesize = partial(_synthesize, generator, candidates, policy, run_id)
    timeout = policy.unit_timeout_seconds
    if not policy.synthesize_with_reading:
        readings = await run_units(
            units, max_concurrency=policy.max_concurrency, timeout_seconds=timeout
        )
        return readings, await synthesize(tuple(s for o in readings for s in o.value.conclusions))
    if policy.max_concurrency == 1:
        readings = await run_units(units, max_concurrency=1, timeout_seconds=timeout)
        return readings, await synthesize(())
    return await asyncio.gather(
        run_units(units, max_concurrency=policy.max_concurrency - 1, timeout_seconds=timeout),
        synthesize(()),
    )


async def _synthesize(
    generator: AgendaSummaryGenerator,
    candidates: tuple[MeetingProposal, ...],
    policy: AgendaSummaryPolicy,
    run_id: Tsid,
    conclusions: tuple[SummarySentence, ...],
) -> UnitOutcome[LeadSynthesis | None]:
    """도입 후보가 없으면 부르지 않습니다. 실패하면 값이 None 이고 호출자가 결정적으로 채웁니다."""
    if not candidates:
        return UnitOutcome(None, None)
    unit = Unit(partial(synthesize_lead, generator, candidates, conclusions, run_id), lambda: None)
    (outcome,) = await run_units(
        [unit], max_concurrency=1, timeout_seconds=policy.unit_timeout_seconds
    )
    return outcome


def _drop_answered_open(
    inputs: MeetingInput, relations: Sequence[MeetingRelation], readings: list[AgendaReading]
) -> tuple[AgendaReading, ...]:
    """회의 어디선가 답이 나온 명제만 가리키는 미결 문장을 뺍니다.

    답은 결론 문장의 근거, 원장이 표시한 해결(`resolves`)과 닫힘, 해결·설명 관계의 도착입니다.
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


def _paragraph(
    inputs: MeetingInput,
    agendas: Agendas,
    cluster: MeetingCluster,
    readings: tuple[AgendaReading, ...],
) -> SummaryParagraph:
    """안건의 조각 해석을 단락 하나로 합칩니다. 골격과 미결 참조는 코드가 채웁니다."""
    pieces = _pieces(agendas, readings, cluster.ordinal)
    skeleton = build_skeleton(inputs, cluster)
    sentences = tuple(s for r in pieces for s in r.sentences)
    return SummaryParagraph(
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


def _topic(inputs: MeetingInput, agendas: Agendas, ordinal: int, first: AgendaReading) -> str:
    """안건 제목 → 첫 처리 단위의 해석 제목 → 안건 첫 명제 본문 앞부분 순으로 씁니다."""
    for title in (agendas.titles[ordinal - 1], first.title):
        if title is not None and (shown := display_text(title)):
            return shown
    head = next(u for u in agendas.units if u.agenda == ordinal).proposals[0]
    content = next(p.content for p in inputs.current_items if p.reference == head)
    return content[:_FALLBACK_TOPIC_CHARACTERS].strip()


def _lead(
    agendas: Agendas,
    paragraphs: tuple[SummaryParagraph, ...],
    readings: tuple[AgendaReading, ...],
    synthesis: LeadSynthesis | None,
    policy: AgendaSummaryPolicy,
) -> tuple[ClusterSentence, tuple[ClusterSentence, ...]]:
    """종합이 있으면 그 결정을 안건 순번으로 옮기고, 없으면 안건 제목과 해석 결론으로 채웁니다."""
    cap = policy.max_lead_decisions
    agenda_of = {ref: u.agenda for u in agendas.units for ref in u.proposals}
    if synthesis is None:
        lead = _fallback_lead(agendas, readings, cap)
    else:
        lead = tuple(
            ClusterSentence(s.text, tuple(dict.fromkeys(agenda_of[r] for r in s.proposals)))
            for s in synthesis.decisions[:cap]
        )
    busiest = max(agendas.clustering.clusters, key=lambda c: (c.signals.conclusions, -c.ordinal))
    if synthesis is not None and synthesis.headline:
        covered = tuple(dict.fromkeys(o for s in lead for o in s.clusters))
        return ClusterSentence(synthesis.headline, covered or (busiest.ordinal,)), lead
    return ClusterSentence(paragraphs[busiest.ordinal - 1].topic, (busiest.ordinal,)), lead


def _fallback_lead(
    agendas: Agendas, readings: tuple[AgendaReading, ...], cap: int
) -> tuple[ClusterSentence, ...]:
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
    return tuple(ClusterSentence(text, (ordinal,)) for ordinal, text in firsts if text)[:cap]


def _split_conclusions(agendas: Agendas, readings: tuple[AgendaReading, ...]) -> int:
    return sum(
        sum(bool(r.conclusions) for r in _pieces(agendas, readings, c.ordinal)) > 1
        for c in agendas.clustering.clusters
    )
