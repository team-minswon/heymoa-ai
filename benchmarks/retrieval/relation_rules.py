"""관계 정의와 후처리 규칙을 yml에서 읽는 설정기입니다."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml

__all__ = [
    "POST_RULE_NAMES",
    "PairPolicy",
    "RULES_PATH",
    "RelationRule",
    "RuleSet",
    "default_rule_set",
    "load_rule_set",
]

RULES_PATH = Path(__file__).parent / "resources/relation-rules.yml"
POST_RULE_NAMES = ("endpoint_kinds", "irreflexive", "pair_policy", "one_relation_per_pair")
_POLICIES = ("coexist", "prefer", "review")
_FIELD = re.compile(r"^[a-z][a-z_]{0,31}$")


@dataclass(frozen=True, slots=True)
class RelationRule:
    name: str
    field: str
    priority: int
    sources: frozenset[str]
    targets: frozenset[str]
    max_targets: int
    definition: str
    counter_example: str
    question: str
    holds: str
    not_holds: str

    def accepts(self, source_kind: str, target_kind: str) -> bool:
        return source_kind in self.sources and target_kind in self.targets


@dataclass(frozen=True, slots=True)
class PairPolicy:
    relations: frozenset[str]
    targets: frozenset[str]
    policy: Literal["coexist", "prefer", "review"]
    keep: str | None = None

    def applies(self, relations: frozenset[str], target_kind: str) -> bool:
        return relations == self.relations and (not self.targets or target_kind in self.targets)


@dataclass(frozen=True, slots=True)
class RuleSet:
    """검증을 마친 설정입니다. 만들어졌으면 서로 어긋난 참조가 없습니다."""

    kinds: Mapping[str, str]
    relations: tuple[RelationRule, ...]
    forbidden_chains: frozenset[tuple[str, str]]
    max_candidates: int
    context_lines: int
    show_graph_path: bool
    skip_when_no_candidates: bool
    omit_empty_questions: bool
    post_rules: tuple[str, ...]
    pair_policies: tuple[PairPolicy, ...] = ()
    default_pair_policy: Literal["coexist", "prefer", "review"] = "review"

    def pair_policy_for(self, relations: frozenset[str], target_kind: str) -> PairPolicy:
        """한 대상에 함께 나온 관계 집합에 맞는 정책입니다. 표에 없으면 기본 정책입니다."""
        return next(
            (policy for policy in self.pair_policies if policy.applies(relations, target_kind)),
            PairPolicy(relations, frozenset(), self.default_pair_policy),
        )

    def relation(self, name: str) -> RelationRule:
        return next(rule for rule in self.relations if rule.name == name)

    def for_source(self, kind: str) -> tuple[RelationRule, ...]:
        """이 종류의 명제가 출발할 수 있는 관계를 yml 순서대로 냅니다."""
        return tuple(rule for rule in self.relations if kind in rule.sources)

    def targets_of(self, kind: str) -> frozenset[str]:
        return frozenset(target for rule in self.for_source(kind) for target in rule.targets)


@cache
def default_rule_set() -> RuleSet:
    return load_rule_set(RULES_PATH)


def load_rule_set(path: Path) -> RuleSet:
    """yml을 읽고 종류·필드·우선순위·체인·후처리 이름의 참조를 검사합니다."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    kinds = dict(raw["kinds"])
    relations = tuple(_relation(name, body, kinds) for name, body in raw["relations"].items())
    _require_unique("field", [rule.field for rule in relations])
    _require_unique("priority", [rule.priority for rule in relations])
    names = {rule.name for rule in relations}
    chains = frozenset((left, right) for left, right in raw.get("forbidden_chains", []))
    if unknown := {name for chain in chains for name in chain} - names:
        raise ValueError(f"forbidden_chains가 없는 관계를 가리킵니다: {sorted(unknown)}")
    post_rules = tuple(raw.get("post_rules", []))
    if unknown_rules := set(post_rules) - set(POST_RULE_NAMES):
        raise ValueError(f"알 수 없는 후처리 규칙입니다: {sorted(unknown_rules)}")
    assembly = raw["assembly"]
    if int(assembly["max_candidates"]) < 1:
        raise ValueError("max_candidates는 1 이상이어야 합니다")
    pair_policies = tuple(_pair_policy(body, names, kinds) for body in raw.get("pair_policies", []))
    default_policy = raw.get("default_pair_policy", "review")
    if default_policy not in ("coexist", "review"):
        raise ValueError("default_pair_policy는 coexist나 review여야 합니다")
    return RuleSet(
        kinds=kinds,
        relations=relations,
        forbidden_chains=chains,
        max_candidates=int(assembly["max_candidates"]),
        context_lines=int(assembly["context_lines"]),
        show_graph_path=bool(assembly["show_graph_path"]),
        skip_when_no_candidates=bool(assembly["skip_when_no_candidates"]),
        omit_empty_questions=bool(assembly["omit_empty_questions"]),
        post_rules=post_rules,
        pair_policies=pair_policies,
        default_pair_policy=default_policy,
    )


def _relation(name: str, body: Mapping[str, Any], kinds: Mapping[str, str]) -> RelationRule:
    rule = RelationRule(
        name=name,
        field=str(body["field"]),
        priority=int(body["priority"]),
        sources=frozenset(body["sources"]),
        targets=frozenset(body["targets"]),
        max_targets=int(body["max_targets"]),
        definition=str(body["definition"]),
        counter_example=str(body["counter_example"]),
        question=str(body["question"]),
        holds=str(body["holds"]),
        not_holds=str(body["not_holds"]),
    )
    if not _FIELD.match(rule.field):
        raise ValueError(f"{name}의 field는 소문자 식별자여야 합니다: {rule.field}")
    if unknown := (rule.sources | rule.targets) - set(kinds):
        raise ValueError(f"{name}이 정의되지 않은 종류를 씁니다: {sorted(unknown)}")
    if rule.max_targets < 1:
        raise ValueError(f"{name}의 max_targets는 1 이상이어야 합니다")
    return rule


def _pair_policy(body: Mapping[str, Any], names: set[str], kinds: Mapping[str, str]) -> PairPolicy:
    relations = frozenset(body["relations"])
    targets = frozenset(body.get("targets", []))
    policy = body["policy"]
    keep = body.get("keep")
    if len(relations) < 2 or relations - names:
        raise ValueError(f"pair_policies의 relations가 잘못됐습니다: {sorted(relations)}")
    if targets - set(kinds):
        raise ValueError(f"pair_policies가 정의되지 않은 종류를 씁니다: {sorted(targets)}")
    if policy not in _POLICIES or (policy == "prefer") != (keep in relations):
        raise ValueError(f"pair_policies의 policy·keep이 맞지 않습니다: {sorted(relations)}")
    return PairPolicy(relations, targets, policy, keep)


def _require_unique(label: str, values: list[Any]) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"관계의 {label}가 겹칩니다")
