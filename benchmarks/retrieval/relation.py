"""live 관계 축(B)의 연관 명제 검색을 재는 합성 corpus와 순위 조합입니다."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

__all__ = [
    "Direction",
    "Edge",
    "Proposition",
    "RelationNote",
    "RelationQuery",
    "allowed_target_kinds",
    "graph_neighbors",
    "load_relation_set",
    "relation_kinds",
    "reserve_by_kind",
    "weighted_rrf",
]

type Ranking = tuple[str, ...]
type Direction = Literal["forward", "reverse", "both"]

# APP-601 `meeting_relation_candidate.py` @ 8598507c 의 의미 관계 여섯과 끝점 종류입니다.
_ENDPOINTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "SUPPORTS": (
        frozenset({"INSIGHT", "STATUS_REPORT", "ISSUE"}),
        frozenset({"DECISION", "INSIGHT"}),
    ),
    "CHALLENGES": (
        frozenset({"INSIGHT", "ISSUE"}),
        frozenset({"DECISION", "INSIGHT", "STATUS_REPORT"}),
    ),
    "EXPLAINS": (frozenset({"INSIGHT"}), frozenset({"ISSUE", "QUESTION", "STATUS_REPORT"})),
    "ADDRESSES": (
        frozenset({"DECISION", "ACTION_ITEM", "INSIGHT"}),
        frozenset({"ISSUE", "QUESTION"}),
    ),
    "IMPLEMENTS": (frozenset({"ACTION_ITEM"}), frozenset({"DECISION"})),
    "UPDATES": (
        frozenset({"STATUS_REPORT"}),
        frozenset({"DECISION", "ACTION_ITEM", "ISSUE"}),
    ),
}
# 근거의 근거, 반박의 반박은 원래 관계가 아니라서 두 단계 확장에서 잇지 않습니다.
_FORBIDDEN_CHAINS = frozenset({("SUPPORTS", "SUPPORTS"), ("CHALLENGES", "CHALLENGES")})


@dataclass(frozen=True, slots=True)
class Proposition:
    id: str
    kind: str
    content: str


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    kind: str


@dataclass(frozen=True, slots=True)
class RelationQuery:
    """새로 확정된 명제 하나와, 그 명제가 관계를 맺어야 하는 기존 명제입니다."""

    id: str
    note_id: str
    kind: str
    content: str
    utterance: str
    relation: str
    targets: frozenset[str]


@dataclass(frozen=True, slots=True)
class RelationNote:
    note_id: str
    propositions: tuple[Proposition, ...]
    edges: tuple[Edge, ...]
    queries: tuple[RelationQuery, ...]


def load_relation_set(path: Path) -> tuple[RelationNote, ...]:
    """합성 관계 corpus를 읽고 끝점 종류와 참조 무결성을 검사합니다."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    notes = tuple(_note(item) for item in raw["notes"])
    ids = [item.id for note in notes for item in note.propositions]
    if len(set(ids)) != len(ids):
        raise ValueError("명제 id가 중복되었습니다")
    return notes


def allowed_target_kinds(source_kind: str) -> frozenset[str]:
    """이 종류의 명제가 어떤 관계로든 가리킬 수 있는 도착 종류입니다."""
    return frozenset(
        kind
        for sources, targets in _ENDPOINTS.values()
        if source_kind in sources
        for kind in targets
    )


def relation_kinds() -> Mapping[str, tuple[frozenset[str], frozenset[str]]]:
    """관계 이름 → (출발 종류, 도착 종류)입니다."""
    return _ENDPOINTS


def weighted_rrf(rankings: Sequence[tuple[Ranking, float]], constant: int) -> Ranking:
    """lane마다 가중치를 곱한 reciprocal rank fusion입니다."""
    scores: dict[str, float] = {}
    for ranking, weight in rankings:
        for rank, candidate in enumerate(ranking, start=1):
            scores[candidate] = scores.get(candidate, 0.0) + weight / (constant + rank)
    return tuple(sorted(scores, key=lambda item: (-scores[item], item)))


def graph_neighbors(
    seeds: Ranking, edges: Sequence[Edge], depth: int, direction: Direction
) -> Ranking:
    """상위 seed에서 활성 간선을 따라 닿는 명제를 seed 순서·hop 순서로 냅니다.

    간선은 한 방향으로 저장되지만 탐색은 방향을 고를 수 있습니다. 역방향은 "이 결정을
    실행하는 할 일"처럼 도착점에서 출발점을 읽는 것이고 새 간선을 만들지 않습니다.
    """
    found: list[str] = []
    for seed in seeds:
        frontier: list[tuple[str, str | None]] = [(seed, None)]
        for _ in range(depth):
            frontier = [
                (neighbor, kind)
                for node, previous in frontier
                for neighbor, kind in _steps(node, edges, direction)
                if (previous, kind) not in _FORBIDDEN_CHAINS
            ]
            found.extend(node for node, _ in frontier if node not in seeds)
    return tuple(dict.fromkeys(found))


def reserve_by_kind(
    ranking: Ranking, kinds: Mapping[str, str], allowed: frozenset[str], per_kind: int
) -> Ranking:
    """도착 종류마다 순위가 높은 per_kind개를 뽑아 원래 순위대로 냅니다. 칸 앞에 먼저 둡니다."""
    reserved = {
        item
        for kind in allowed
        for item in [item for item in ranking if kinds[item] == kind][:per_kind]
    }
    return tuple(item for item in ranking if item in reserved)


def _steps(node: str, edges: Sequence[Edge], direction: Direction) -> list[tuple[str, str]]:
    forward = [(edge.target, edge.kind) for edge in edges if edge.source == node]
    reverse = [(edge.source, edge.kind) for edge in edges if edge.target == node]
    return {"forward": forward, "reverse": reverse, "both": forward + reverse}[direction]


def _note(raw: dict[str, Any]) -> RelationNote:
    note_id = str(raw["note_id"])
    propositions = tuple(Proposition(**item) for item in raw["propositions"])
    kinds = {item.id: item.kind for item in propositions}
    edges = tuple(Edge(**item) for item in raw["edges"])
    for edge in edges:
        _require_endpoint(edge.kind, kinds[edge.source], kinds[edge.target])
    queries = tuple(
        RelationQuery(
            item["id"],
            note_id,
            item["kind"],
            item["content"],
            item["utterance"],
            item["relation"],
            frozenset(item["targets"]),
        )
        for item in raw["queries"]
    )
    for query in queries:
        for target in query.targets:
            _require_endpoint(query.relation, query.kind, kinds[target])
    return RelationNote(note_id, propositions, edges, queries)


def _require_endpoint(relation: str, source_kind: str, target_kind: str) -> None:
    sources, targets = _ENDPOINTS[relation]
    if source_kind not in sources or target_kind not in targets:
        raise ValueError(f"{relation}은 {source_kind} → {target_kind}를 잇지 않습니다")
