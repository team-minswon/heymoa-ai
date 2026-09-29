"""실제 간선에 틀린 곳 하나를 넣은 변형입니다. 판정자가 틀린 간선을 가르는지 보는 유효성 검사에 씁니다.

변형은 셋입니다. 대상을 그 출발이 한 번도 묻지 않은 명제로 바꾸고, 출발과 도착을 뒤집고, 관계
이름을 다른 관계로 바꿉니다. 대상은 원래 도착과 같은 종류를, 관계는 두 명제 종류가 받는 것을
먼저 골라 종류 규칙만으로는 가려지지 않게 합니다. 고르는 순서는 id·정책 순서라 몇 번 돌려도 같습니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from benchmarks.grading.edges.edges import Edge
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["Injection", "Variant", "inject"]


# 변형 이름과 변형 결과는 늘 같이 쓰여 한 파일에 둡니다.
class Injection(StrEnum):
    SWAP_TARGET = "대상 바꿔치기"
    FLIP_DIRECTION = "방향 뒤집기"
    CHANGE_RELATION = "관계 종류 바꾸기"


@dataclass(frozen=True, slots=True)
class Variant:
    injection: Injection
    original: Edge
    edge: Edge

    @property
    def key(self) -> str:
        return f"{self.injection.name}|{self.original.key}"


def inject(
    edge: Edge, candidates: Iterable[Edge], rules: Mapping[str, RelationRule]
) -> tuple[Variant, ...]:
    """간선 하나의 변형입니다. 바꿀 재료가 없는 변형은 빠집니다."""
    pool = tuple(candidates)
    made = {
        Injection.SWAP_TARGET: _swap_target(edge, pool),
        Injection.FLIP_DIRECTION: replace(edge, source=edge.target, target=edge.source),
        Injection.CHANGE_RELATION: _change_relation(edge, rules),
    }
    return tuple(Variant(name, edge, found) for name, found in made.items() if found is not None)


def _swap_target(edge: Edge, pool: tuple[Edge, ...]) -> Edge | None:
    asked = {e.target.id for e in pool if e.note_id == edge.note_id and e.source == edge.source}
    endpoints = {
        point.id: point for e in pool if e.note_id == edge.note_id for point in (e.source, e.target)
    }
    unrelated = sorted(
        (point for point in endpoints.values() if point.id not in asked | {edge.source.id}),
        key=lambda point: (point.kind != edge.target.kind, point.id),
    )
    return replace(edge, target=unrelated[0]) if unrelated else None


def _change_relation(edge: Edge, rules: Mapping[str, RelationRule]) -> Edge | None:
    others = [name for name in rules if name != edge.relation]
    if not others:
        return None
    kinds = (ProposalKind(edge.source.kind), ProposalKind(edge.target.kind))
    accepted = [name for name in others if rules[name].accepts(*kinds)]
    return replace(edge, relation=(accepted or others)[0])
