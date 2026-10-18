"""안건별 판정에서 가장 최근의 관련 안건 하나를 고릅니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto
from heymoa.application.services.meeting_analysis.agenda.agenda_points import (
    AgendaKey,
    AgendaPoint,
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
    heres: Sequence[AgendaPoint], judgments: Sequence[AgendaJudgment]
) -> tuple[AgendaLinkDto, ...]:
    grouped: dict[AgendaKey, dict[AgendaKey, AgendaJudgment]] = {}
    for vote in judgments:
        if vote.candidate.order < vote.here.order:
            grouped.setdefault(vote.here.key, {}).setdefault(vote.candidate.key, vote)
    links = []
    for here in sorted(heres, key=lambda point: point.order):
        target = max(
            (
                vote.candidate
                for vote in grouped.get(here.key, {}).values()
                if vote.linked or vote.earlier
            ),
            key=lambda point: point.order,
            default=None,
        )
        if target is None:
            continue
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
