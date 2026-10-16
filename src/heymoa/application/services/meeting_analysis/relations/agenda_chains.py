"""안건별 판정을 모아 알려진 사슬의 바로 앞 단계 하나를 고릅니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto
from heymoa.application.services.meeting_analysis.relations.agenda_points import (
    AgendaKey,
    AgendaPoint,
    known_parents,
)

__all__ = ["AgendaJudgment", "ancestors", "chain_links"]


@dataclass(frozen=True, slots=True)
class AgendaJudgment:
    here: AgendaPoint
    candidate: AgendaPoint
    linked: bool
    earlier: bool


def ancestors(key: AgendaKey, parents: Mapping[AgendaKey, AgendaKey]) -> tuple[AgendaKey, ...]:
    found: list[AgendaKey] = []
    seen = {key}
    while key in parents and parents[key] not in seen:
        key = parents[key]
        seen.add(key)
        found.append(key)
    return tuple(found)


def chain_links(
    heres: Sequence[AgendaPoint], priors: Sequence[AgendaPoint], judgments: Sequence[AgendaJudgment]
) -> tuple[AgendaLinkDto, ...]:
    parents = known_parents(priors)
    grouped: dict[AgendaKey, dict[AgendaKey, AgendaJudgment]] = {}
    for vote in judgments:
        if vote.candidate.order < vote.here.order:
            grouped.setdefault(vote.here.key, {}).setdefault(vote.candidate.key, vote)
    links = []
    for here in sorted(heres, key=lambda point: point.order):
        votes = tuple(grouped.get(here.key, {}).values())
        target = _predecessor(votes, parents)
        if target is None:
            continue
        parents[here.key] = target.key
        links.append(
            AgendaLinkDto(
                target.note_id,
                target.agenda_id,
                here.agenda_id,
                here.ref,
                target.ref,
            )
        )
    return tuple(links)


def _predecessor(
    votes: Sequence[AgendaJudgment], parents: Mapping[AgendaKey, AgendaKey]
) -> AgendaPoint | None:
    skipped = {
        ancestor
        for vote in votes
        if vote.linked or vote.earlier
        for ancestor in ancestors(vote.candidate.key, parents)
    }
    direct = [vote.candidate for vote in votes if vote.linked and vote.candidate.key not in skipped]
    return max(direct, key=lambda point: point.order, default=None)
