"""회의 중 관계 호출에 새 명제마다 실을 후보를 고릅니다.

후보는 셋을 합칩니다. 같은 창의 새 명제, 직전 안건 가운데 새 명제와 가까운 안건의 소속, 그 밖에서 가중치 합
상위 몇 개입니다. 「결정의 이유」로 이어질 수 있는 종류의 쌍만 남기고, 후보가 없는 새 명제는 싣지 않습니다.
안건과의 가까움은 소속 명제와의 의미 유사도 평균입니다 — 임베딩이 정규화돼 있어 평균 벡터와의 내적과 같습니다.
"""

import statistics
from collections.abc import Mapping, Sequence

from heymoa.application.dto.agendas import NoteAgendasDto, SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.agendas import RelationCandidatePolicy

__all__ = ["pick_candidates"]

type Similarities = Mapping[Tsid, Mapping[Tsid, float]]
"""새 명제 id → (다른 명제 id → 의미 유사도)."""


def pick_candidates(
    new: Sequence[SettleProposalDto],
    older: Sequence[SettleProposalDto],
    similarities: Similarities,
    agendas: NoteAgendasDto,
    policy: RelationCandidatePolicy,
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
        near = [o.id for o in new if o.id != item.id and _linkable(item, o, policy)]
        grouped = _agenda_members(item, older, similarities, agendas, policy)
        taken = set(near) | set(grouped)
        pool = [o for o in older if o.id not in taken and _linkable(item, o, policy)]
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
    return [o.id for g in closest for o in g if _linkable(item, o, policy)]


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


def _linkable(a: SettleProposalDto, b: SettleProposalDto, policy: RelationCandidatePolicy) -> bool:
    """두 명제 사이에 어느 방향으로든 「결정의 이유」가 설 수 있나입니다."""
    return _reason_of(a, b, policy) or _reason_of(b, a, policy)


def _reason_of(
    fact: SettleProposalDto, decision: SettleProposalDto, policy: RelationCandidatePolicy
) -> bool:
    """사실이 결정의 이유 후보인가입니다. 결정보다 먼저 나온 사실만 — 결정 뒤 사실을 거슬러 이은 간선은
    병렬 트랙 실험에서 관대 정밀이 58% 였습니다."""
    return (
        fact.kind in policy.sources
        and decision.kind in policy.targets
        and fact.last_sequence <= decision.last_sequence
    )
