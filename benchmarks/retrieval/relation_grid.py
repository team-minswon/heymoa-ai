"""lane 순위를 조합 격자로 섞어 관계 대상 회수 지표를 냅니다."""

from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from itertools import product
from typing import Any

from benchmarks.retrieval.relation import (
    Direction,
    Edge,
    RelationQuery,
    allowed_target_kinds,
    graph_neighbors,
    reserve_by_kind,
    weighted_rrf,
)

__all__ = ["GridConfig", "LaneRankings", "evaluate_grid", "grid_configs"]

type Ranking = tuple[str, ...]
type LaneRankings = Mapping[tuple[str, str], Mapping[str, Ranking]]
"""(lane, 질의 변형) → 질의 id → 전체 명제 순위입니다."""

K_VALUES = (1, 3, 4, 6, 8, 12, 16, 24, 32, 64)
_SEEDS = 3
_WEIGHTS = ((1.0, 1.0), (2.0, 1.0), (1.0, 2.0))


@dataclass(frozen=True, slots=True)
class GridConfig:
    scope: str
    variant: str
    dense: str | None
    lexical: str | None
    dense_weight: float
    lexical_weight: float
    rrf_k: int
    graph_depth: int
    graph_direction: Direction | None
    graph_weight: float
    kind_filter: bool
    reserve_per_kind: int


def grid_configs(
    dense_lanes: tuple[str, ...], lexical_lanes: tuple[str, ...]
) -> Iterator[GridConfig]:
    """의미 없는 중복(단일 lane의 가중치·k 변형)을 뺀 조합을 냅니다."""
    directions: tuple[Direction, ...] = ("forward", "reverse", "both")
    graphs: list[tuple[int, Direction | None, float]] = [(0, None, 0.0)]
    graphs += list(product((1, 2), directions, (0.5, 1.0)))
    for scope, variant, dense, lexical, graph, kind_filter, reserve in product(
        ("note", "all"),
        ("utterance", "content"),
        (None, *dense_lanes),
        (None, *lexical_lanes),
        graphs,
        (False, True),
        (0, 1),
    ):
        if dense is None and lexical is None:
            continue
        lanes = (dense is not None) + (lexical is not None) + (graph[0] > 0)
        weights = _WEIGHTS if dense and lexical else ((1.0, 1.0),)
        for (dense_weight, lexical_weight), rrf_k in product(
            weights, (10, 30, 60) if lanes > 1 else (60,)
        ):
            yield GridConfig(
                scope,
                variant,
                dense,
                lexical,
                dense_weight,
                lexical_weight,
                rrf_k,
                graph[0],
                graph[1],
                graph[2],
                kind_filter,
                reserve,
            )


def evaluate_grid(
    configs: Iterator[GridConfig],
    queries: tuple[RelationQuery, ...],
    lanes: LaneRankings,
    kinds: Mapping[str, str],
    notes: Mapping[str, str],
    edges: Mapping[str, tuple[Edge, ...]],
) -> list[dict[str, Any]]:
    """조합마다 hit@K·MRR·관계 종류별 hit@8·질의별 첫 정답 순위를 냅니다."""
    rows = []
    for config in configs:
        ranks = {
            query.id: _first_target_rank(config, query, lanes, kinds, notes, edges[query.note_id])
            for query in queries
        }
        rows.append(asdict(config) | _metrics(queries, ranks))
    return rows


def _first_target_rank(
    config: GridConfig,
    query: RelationQuery,
    lanes: LaneRankings,
    kinds: Mapping[str, str],
    notes: Mapping[str, str],
    edges: tuple[Edge, ...],
) -> int | None:
    def scoped(ranking: Ranking) -> Ranking:
        if config.scope == "all":
            return ranking
        return tuple(item for item in ranking if notes[item] == query.note_id)

    parts: list[tuple[Ranking, float]] = []
    if config.dense:
        parts.append((scoped(lanes[config.dense, config.variant][query.id]), config.dense_weight))
    if config.lexical:
        parts.append(
            (scoped(lanes[config.lexical, config.variant][query.id]), config.lexical_weight)
        )
    base = weighted_rrf(parts, config.rrf_k)
    if config.graph_direction is not None:
        neighbors = graph_neighbors(
            base[:_SEEDS], edges, config.graph_depth, config.graph_direction
        )
        base = weighted_rrf((*parts, (neighbors, config.graph_weight)), config.rrf_k)
    allowed = allowed_target_kinds(query.kind)
    if config.kind_filter:
        base = tuple(item for item in base if kinds[item] in allowed)
    return _rank_with_reserve(base, query.targets, kinds, allowed, config.reserve_per_kind)


def _rank_with_reserve(
    ranking: Ranking,
    targets: frozenset[str],
    kinds: Mapping[str, str],
    allowed: frozenset[str],
    per_kind: int,
) -> int | None:
    """정답이 처음 들어오는 가장 작은 칸 수입니다. 예약은 칸 수마다 다시 적용합니다."""
    if not per_kind:
        return next((index for index, item in enumerate(ranking, 1) if item in targets), None)
    head = reserve_by_kind(ranking, kinds, allowed, per_kind)
    for size in range(1, len(ranking) + 1):
        kept = head[:size]
        window = (*kept, *[item for item in ranking if item not in kept][: size - len(kept)])
        if targets & set(window):
            return size
    return None


def _metrics(queries: tuple[RelationQuery, ...], ranks: Mapping[str, int | None]) -> dict[str, Any]:
    total = len(queries)
    by_relation: dict[str, list[int | None]] = {}
    for query in queries:
        by_relation.setdefault(query.relation, []).append(ranks[query.id])
    return {
        "hit_at": {k: sum(_hit(rank, k) for rank in ranks.values()) / total for k in K_VALUES},
        "mrr": sum(1 / rank for rank in ranks.values() if rank) / total,
        "hit8_by_relation": {
            relation: sum(_hit(rank, 8) for rank in values) / len(values)
            for relation, values in sorted(by_relation.items())
        },
        "first_target_rank": dict(ranks),
    }


def _hit(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k
