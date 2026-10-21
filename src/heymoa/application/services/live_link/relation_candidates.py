"""회의 중 관계 호출에 새 명제마다 실을 후보를 고릅니다.

후보는 셋을 합칩니다. 같은 창의 새 명제, 직전 안건 가운데 새 명제와 가까운 안건의 소속, 그 밖에서 가중치 합
상위 몇 개입니다. 관계 후보의 출발·도착 종류에 맞는 쌍만 남기고, 후보가 없는 새 명제는 싣지 않습니다.
안건과의 가까움은 소속 명제와의 의미 유사도 평균입니다 — 임베딩이 정규화돼 있어 평균 벡터와의 내적과 같습니다.
"""

import statistics
from collections.abc import Mapping, Sequence

from heymoa.application.dto.agendas import NoteAgendasDto, SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.agendas import RelationCandidatePolicy
from heymoa.application.policies.relations import RelationPolicy

__all__ = ["pick_candidates"]

type Similarities = Mapping[Tsid, Mapping[Tsid, float]]
"""새 명제 id → (다른 명제 id → 의미 유사도)."""


def pick_candidates(  # noqa: PLR0913 — 검색 예산과 관계 끝점 정책을 각각 받습니다
    new: Sequence[SettleProposalDto],
    older: Sequence[SettleProposalDto],
    similarities: Similarities,
    agendas: NoteAgendasDto,
    policy: RelationCandidatePolicy,
    relations: RelationPolicy,
) -> dict[Tsid, tuple[Tsid, ...]]:
    """새 명제 id → 후보 id 들입니다. 후보가 하나도 없는 새 명제는 빠집니다.

    Args:
        new: 이번 구간의 새 명제.
        older: 이미 관계를 본 열린 명제. 가까운 안건의 소속과 가중치 검색이 여기서 고릅니다.
        similarities: 새 명제마다 다른 명제와의 의미 유사도. 없는 쌍은 0 으로 봅니다.
        agendas: 직전에 확정된 안건. 관계 호출은 이번 주기의 안건을 기다리지 않습니다.
    """
    picked: dict[Tsid, tuple[Tsid, ...]] = {}
    for item in new:
        eligible = [o for o in older if _linkable(item, o, policy, relations)]
        near = [o.id for o in new if o.id != item.id and _linkable(item, o, policy, relations)]
        grouped = _agenda_members(item, eligible, similarities, agendas, policy)
        taken = set(near) | set(grouped)
        pool = [o for o in eligible if o.id not in taken]
        searched = _search(item, pool, similarities.get(item.id, {}), policy)
        chosen = tuple(dict.fromkeys([*near, *grouped, *searched]))[: policy.max_candidates]
        if chosen:
            picked[item.id] = chosen
    return picked


def _agenda_members(
    item: SettleProposalDto,
    older: Sequence[SettleProposalDto],
    similarities: Similarities,
    agendas: NoteAgendasDto,
    policy: RelationCandidatePolicy,
) -> list[Tsid]:
    by_id = {o.id: o for o in older}
    near_item = similarities.get(item.id, {})
    groups = [[by_id[p] for p in agenda.proposal_ids if p in by_id] for agenda in agendas.agendas]
    groups = [g for g in groups if g]
    closest = sorted(
        groups,
        key=lambda g: -statistics.fmean(near_item.get(o.id, 0.0) for o in g),
    )[: policy.agenda_groups]
    return [o.id for g in closest for o in g]


def _search(
    item: SettleProposalDto,
    pool: Sequence[SettleProposalDto],
    near_item: Mapping[Tsid, float],
    policy: RelationCandidatePolicy,
) -> list[Tsid]:
    """풀 안에서 정규화한 의미 유사도·근거 위치와 종류·같은 창 가산의 합으로 상위 몇 개입니다."""
    if not pool or not policy.retrieved:
        return []
    semantic = _standardized([near_item.get(o.id, 0.0) for o in pool])
    distance = _standardized([float(o.last_sequence) for o in pool])
    score = {
        o.id: policy.semantic_weight * semantic[k]
        + policy.distance_weight * distance[k]
        + policy.kind_bonus.get(o.kind, 0.0)
        + (
            policy.near_bonus
            if abs(item.last_sequence - o.last_sequence) <= policy.near_sequences
            else 0.0
        )
        for k, o in enumerate(pool)
    }
    return sorted(score, key=lambda p: -score[p])[: policy.retrieved]


def _standardized(values: Sequence[float]) -> list[float]:
    mean = statistics.fmean(values)
    spread = statistics.pstdev(values)
    return [(v - mean) / spread if spread else 0.0 for v in values]


def _linkable(
    a: SettleProposalDto,
    b: SettleProposalDto,
    policy: RelationCandidatePolicy,
    relations: RelationPolicy,
) -> bool:
    """실제 관계가 가능한 종류 쌍만 검색 예산을 사용합니다. 시간순으로 방향을 제한하지 않습니다."""
    searchable = (a.kind in policy.sources and b.kind in policy.targets) or (
        b.kind in policy.sources and a.kind in policy.targets
    )
    return searchable and any(
        rule.accepts(a.kind, b.kind) or rule.accepts(b.kind, a.kind)
        for rule in relations.relations.values()
    )
