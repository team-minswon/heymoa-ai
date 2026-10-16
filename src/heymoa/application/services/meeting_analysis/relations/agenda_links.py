"""회의 안 후보와 의미 검색 후보를 판정 묶음으로 만듭니다."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.agenda_chains import (
    AgendaJudgment,
    ancestors,
)
from heymoa.application.services.meeting_analysis.relations.agenda_points import (
    AgendaKey,
    AgendaPoint,
    known_parents,
)

__all__ = ["AgendaLinkCall", "agenda_link_calls", "within_calls", "agenda_judgments", "sketch_text"]


@dataclass(frozen=True, slots=True)
class AgendaLinkCall:
    inputs: AgendaLinkInputDto
    heres: tuple[AgendaPoint, ...]
    pool: tuple[AgendaPoint, ...]


def sketch_text(sketch: AgendaSketchDto) -> str:
    return f"{sketch.title}. " + " ".join(sketch.lines)


def within_calls(
    heres: Sequence[AgendaPoint], policy: MeetingLinksPolicy
) -> tuple[AgendaLinkCall, ...]:
    ranked = [tuple(point for point in heres if point.order < here.order) for here in heres]
    return _batches(heres, ranked, {}, policy.agenda_batch)


def agenda_link_calls(
    heres: Sequence[AgendaPoint],
    priors: Sequence[AgendaPoint],
    here_vectors: Sequence[Sequence[float]],
    prior_vectors: Sequence[Sequence[float]],
    policy: MeetingLinksPolicy,
) -> tuple[AgendaLinkCall, ...]:
    if len(heres) != len(here_vectors) or len(priors) != len(prior_vectors):
        raise ValueError("안건 수와 임베딩 수가 다릅니다")
    parents = known_parents(priors)
    tips = _tips(priors, parents)
    ranked = []
    for vector in here_vectors:
        seeds = tuple(priors[i] for i in _nearest(vector, prior_vectors, policy.agenda_candidates))
        expanded = {point.key: point for point in seeds}
        for point in seeds:
            tip = tips[point.key]
            expanded.setdefault(tip.key, tip)
        ranked.append(tuple(expanded.values()))
    return _batches(heres, ranked, {point.key: point for point in priors}, policy.agenda_batch)


def agenda_judgments(
    call: AgendaLinkCall, drafts: Sequence[AgendaLinkDraftDto]
) -> tuple[AgendaJudgment, ...]:
    found: dict[tuple[int, int], AgendaJudgment] = {}
    for draft in drafts:
        if not 0 <= draft.here < len(call.heres):
            continue
        if draft.candidate not in call.inputs.heres[draft.here].candidates:
            continue
        key = draft.here, draft.candidate
        found.setdefault(
            key,
            AgendaJudgment(
                call.heres[draft.here],
                call.pool[draft.candidate],
                draft.linked,
                draft.earlier,
            ),
        )
    return tuple(found.values())


def _tips(
    points: Sequence[AgendaPoint], parents: dict[AgendaKey, AgendaKey]
) -> dict[AgendaKey, AgendaPoint]:
    tips = {point.key: point for point in points}
    for point in points:
        for ancestor in ancestors(point.key, parents):
            if point.order > tips[ancestor].order:
                tips[ancestor] = point
    return tips


def _batches(
    heres: Sequence[AgendaPoint],
    ranked: Sequence[tuple[AgendaPoint, ...]],
    context: dict[AgendaKey, AgendaPoint],
    size: int,
) -> tuple[AgendaLinkCall, ...]:
    ordered = list(zip(heres, ranked, strict=True))
    return tuple(
        _call(selected, context)
        for start in range(0, len(ordered), size)
        if (
            selected := [
                (here, candidates)
                for here, candidates in ordered[start : start + size]
                if candidates
            ]
        )
    )


def _call(
    selected: Sequence[tuple[AgendaPoint, tuple[AgendaPoint, ...]]],
    context: dict[AgendaKey, AgendaPoint],
) -> AgendaLinkCall:
    pool = {point.key: point for _, candidates in selected for point in candidates}
    parents = known_parents(tuple(context.values()))
    for point in tuple(pool.values()):
        for ancestor in ancestors(point.key, parents):
            pool.setdefault(ancestor, context[ancestor])
    positions = {key: i for i, key in enumerate(pool)}
    chains = _chains(pool, parents, positions)
    return AgendaLinkCall(
        AgendaLinkInputDto(
            tuple(
                AgendaLinkHereDto(here.sketch, tuple(positions[p.key] for p in candidates))
                for here, candidates in selected
            ),
            tuple(point.sketch for point in pool.values()),
            chains,
        ),
        tuple(here for here, _ in selected),
        tuple(pool.values()),
    )


def _chains(
    pool: dict[AgendaKey, AgendaPoint],
    parents: dict[AgendaKey, AgendaKey],
    positions: dict[AgendaKey, int],
) -> tuple[tuple[int, ...], ...]:
    children = set(parents.values())
    return tuple(
        tuple(positions[ancestor] for ancestor in reversed(ancestors(key, parents)))
        + (positions[key],)
        for key in pool
        if key in parents and key not in children
    )


def _nearest(vector: Sequence[float], others: Sequence[Sequence[float]], k: int) -> tuple[int, ...]:
    if not vector or not all(math.isfinite(value) for value in vector):
        raise ValueError("안건 임베딩이 비었거나 유효하지 않습니다")
    scores = []
    for index, other in enumerate(others):
        if len(other) != len(vector) or not all(math.isfinite(value) for value in other):
            raise ValueError("안건 임베딩의 차원이나 값이 유효하지 않습니다")
        scores.append((sum(a * b for a, b in zip(vector, other, strict=True)), index))
    return tuple(index for _, index in sorted(scores, reverse=True)[:k])
