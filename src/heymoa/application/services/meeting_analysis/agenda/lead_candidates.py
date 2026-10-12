"""결정 종합에 싣는 회의 결정 후보를 고릅니다. 모델 호출은 없습니다.

후보는 명제 수가 아니라 합의 신호로 고릅니다. 입력만으로 보이는 신호는 둘입니다 — 다른 사람이 그
자리에서 받았는가(인용 발화에 화자가 둘 이상이거나, 인용 발화 바로 다음 발화를 다른 사람이 했다),
같은 안건에서 그 신호가 있는 할 일이 뒤따르는가. 한 사람이 이어서 읽은 원고 속 결정은 둘 다 없어서
빠집니다. 화자를 모르는 발화는 신호를 판정할 수 없어 받은 것으로 봅니다.

할 일은 거르지 않습니다. 짧은 팀 회의에서는 한 사람이 받는 말 없이 할 일을 정리해서, 신호로 거르면
실제 할 일이 빠졌습니다.
"""

from bisect import bisect_right
from collections.abc import Mapping

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingUtteranceDto,
    ProposalReferenceDto,
)
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_analysis.agenda.agendas import Agendas
from heymoa.domain.value_objects.meeting_summary import CONCLUSION_KINDS
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["lead_candidates"]


def lead_candidates(
    inputs: MeetingInputDto, agendas: Agendas, policy: AgendaSummaryPolicy
) -> tuple[MeetingProposalDto, ...]:
    """결정 종합에 싣는 회의 결정 후보입니다. 정책이 거르기를 끄면 결정·할 일 전부입니다."""
    if policy.screen_lead_candidates:
        return _select_lead_candidates(inputs, agendas)
    return _list_lead_items(inputs, agendas)


def _select_lead_candidates(
    inputs: MeetingInputDto, agendas: Agendas
) -> tuple[MeetingProposalDto, ...]:
    """할 일 전부와 합의 신호가 있는 결정을 마지막으로 다룬 순서로 돌려줍니다.

    회의의 화자가 한 명 이하면 신호가 생길 수 없으므로 거르지 않습니다.
    """
    order = _order(agendas)
    agenda_of = {ref: u.agenda for u in agendas.units for ref in u.proposals}
    items = _list_lead_items(inputs, agendas)
    if len({u.speaker_id for u in inputs.utterances if u.speaker_id is not None}) < 2:
        return items
    transcript = _Transcript(inputs.utterances)
    replied = {p.reference for p in items if transcript.has_reply(p)}
    last_action = {
        agenda_of[p.reference]: order[p.reference]
        for p in items
        if p.kind is ProposalKind.ACTION_ITEM
        and p.reference in replied
        and p.reference in agenda_of
    }
    return tuple(
        p
        for p in items
        if p.kind is ProposalKind.ACTION_ITEM
        or p.reference in replied
        or _is_followed(p, agenda_of, order, last_action)
    )


def _list_lead_items(inputs: MeetingInputDto, agendas: Agendas) -> tuple[MeetingProposalDto, ...]:
    """거르기 전의 회의 결정 후보, 곧 결정·할 일 전부를 마지막으로 다룬 순서로 돌려줍니다."""
    timeline = agendas.timeline
    return tuple(
        sorted(
            (p for p in inputs.current_items if p.kind in CONCLUSION_KINDS),
            key=lambda p: timeline.last_key((p.reference,)),
        )
    )


def _order(agendas: Agendas) -> dict[ProposalReferenceDto, int]:
    return {ref: i for i, ref in enumerate(r for u in agendas.units for r in u.proposals)}


def _is_followed(
    proposal: MeetingProposalDto,
    agenda_of: Mapping[ProposalReferenceDto, int],
    order: Mapping[ProposalReferenceDto, int],
    last_action: Mapping[int, int],
) -> bool:
    """같은 안건에서 신호가 있는 할 일이 이 결정보다 뒤에 있습니다."""
    agenda = agenda_of.get(proposal.reference)
    last = None if agenda is None else last_action.get(agenda)
    return (
        proposal.kind is ProposalKind.DECISION
        and last is not None
        and last > order[proposal.reference]
    )


class _Transcript:
    """발화를 id 와 발화 순으로 한 번 정리해 둡니다. 명제마다 전사를 다시 훑지 않습니다."""

    def __init__(self, utterances: tuple[MeetingUtteranceDto, ...]) -> None:
        self._by_id = {u.id: u for u in utterances}
        self._ordered = sorted(utterances, key=lambda u: u.sequence)
        self._sequences = [u.sequence for u in self._ordered]

    def has_reply(self, proposal: MeetingProposalDto) -> bool:
        cited = [u for c in proposal.citations if (u := self._by_id.get(c.segment_id))]
        if not cited:
            return True
        speakers = {u.speaker_id for u in cited}
        if None in speakers or len(speakers) > 1:
            return True
        position = bisect_right(self._sequences, max(u.sequence for u in cited))
        if position == len(self._ordered):
            return False
        after = self._ordered[position]
        return after.speaker_id is None or after.speaker_id not in speakers
