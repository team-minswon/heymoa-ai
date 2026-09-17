"""새 명제의 종류에 맞춰 관계 질문·후보·스키마를 조립하고, 응답을 설정한 규칙으로 후처리합니다."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.retrieval.relation import Edge, Proposition
from benchmarks.retrieval.relation_rules import RelationRule, RuleSet

__all__ = [
    "POST_RULES",
    "AssembledCall",
    "Link",
    "NewProposition",
    "Rejection",
    "assemble",
    "postprocess",
]


@dataclass(frozen=True, slots=True)
class NewProposition:
    id: str
    kind: str
    content: str
    utterance: str
    context: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AssembledCall:
    """호출 한 번의 재료입니다. system·schema는 출발 종류가 같으면 늘 같습니다."""

    source: NewProposition
    relations: tuple[RelationRule, ...]
    system: str
    user: str
    schema: dict[str, Any]
    candidates: Mapping[str, tuple[str, ...]]
    """관계 field → 후보 번호 순서대로의 전역 명제 id입니다."""


@dataclass(frozen=True, slots=True)
class Link:
    source: str
    target: str
    relation: str


@dataclass(frozen=True, slots=True)
class Rejection:
    link: Link | None
    reason: str


def assemble(
    rules: RuleSet,
    source: NewProposition,
    shortlist: Sequence[str],
    propositions: Mapping[str, Proposition],
    edges: Sequence[Edge],
) -> AssembledCall | None:
    """출발 종류가 가질 수 있는 관계마다 도착 종류가 맞는 후보만 묶어 질문을 만듭니다.

    Returns:
        물을 것이 없으면 None입니다. 출발할 수 있는 관계가 없거나, `skip_when_no_candidates`가
        켜져 있고 모든 질문의 후보가 비었을 때입니다.
    """
    relations = rules.for_source(source.kind)
    candidates = {
        rule.field: tuple(
            item
            for item in shortlist
            if item != source.id and propositions[item].kind in rule.targets
        )[: rules.max_candidates]
        for rule in relations
    }
    if rules.omit_empty_questions:
        relations = tuple(rule for rule in relations if candidates[rule.field])
    if not relations or (
        rules.skip_when_no_candidates and not any(candidates[rule.field] for rule in relations)
    ):
        return None
    return AssembledCall(
        source=source,
        relations=relations,
        system=_system(rules, source.kind, relations),
        user=_user(rules, source, relations, candidates, propositions, edges),
        schema=_schema(rules, source.kind, relations),
        candidates=candidates,
    )


def postprocess(
    rules: RuleSet, call: AssembledCall, raw: str | None, kinds: Mapping[str, str]
) -> tuple[tuple[Link, ...], tuple[Rejection, ...]]:
    """번호를 전역 id로 되돌리고 `post_rules`를 적힌 순서대로 적용합니다."""
    try:
        body = json.loads(raw or "")
        answers = {rule.field: body[rule.field] for rule in call.relations}
    except (json.JSONDecodeError, KeyError, TypeError):
        return (), (Rejection(None, "SCHEMA"),)
    links: list[Link] = []
    rejected: list[Rejection] = []
    for rule in call.relations:
        for number in answers[rule.field]:
            index = int(number) - 1
            if not 0 <= index < len(call.candidates[rule.field]):
                rejected.append(Rejection(None, "UNKNOWN_CANDIDATE"))
                continue
            links.append(Link(call.source.id, call.candidates[rule.field][index], rule.name))
    for name in rules.post_rules:
        links, dropped = POST_RULES[name](rules, call.source, links, kinds)
        rejected += dropped
    return tuple(links), tuple(rejected)


type _PostRule = Callable[
    [RuleSet, NewProposition, list[Link], Mapping[str, str]],
    tuple[list[Link], list[Rejection]],
]


def _endpoint_kinds(
    rules: RuleSet, source: NewProposition, links: list[Link], kinds: Mapping[str, str]
) -> tuple[list[Link], list[Rejection]]:
    return _split(
        links,
        lambda link: rules.relation(link.relation).accepts(source.kind, kinds[link.target]),
        "ENDPOINT_KIND",
    )


def _irreflexive(
    rules: RuleSet, source: NewProposition, links: list[Link], kinds: Mapping[str, str]
) -> tuple[list[Link], list[Rejection]]:
    return _split(links, lambda link: link.source != link.target, "IRREFLEXIVE")


def _one_relation_per_pair(
    rules: RuleSet, source: NewProposition, links: list[Link], kinds: Mapping[str, str]
) -> tuple[list[Link], list[Rejection]]:
    best: dict[str, Link] = {}
    for link in sorted(links, key=lambda item: rules.relation(item.relation).priority):
        best.setdefault(link.target, link)
    kept = set(best.values())
    return _split(links, lambda link: link in kept, "LOWER_PRIORITY_ON_SAME_PAIR")


def _pair_policy(
    rules: RuleSet, source: NewProposition, links: list[Link], kinds: Mapping[str, str]
) -> tuple[list[Link], list[Rejection]]:
    by_target: dict[str, list[Link]] = {}
    for link in links:
        by_target.setdefault(link.target, []).append(link)
    kept: list[Link] = []
    rejected: list[Rejection] = []
    for target, group in by_target.items():
        if len(group) == 1:
            kept += group
            continue
        policy = rules.pair_policy_for(frozenset(link.relation for link in group), kinds[target])
        if policy.policy == "coexist":
            kept += group
        elif policy.policy == "prefer":
            kept += [link for link in group if link.relation == policy.keep]
            rejected += [
                Rejection(link, "PAIR_PREFER") for link in group if link.relation != policy.keep
            ]
        else:
            rejected += [Rejection(link, "PAIR_REVIEW") for link in group]
    return kept, rejected


POST_RULES: Mapping[str, _PostRule] = {
    "pair_policy": _pair_policy,
    "endpoint_kinds": _endpoint_kinds,
    "irreflexive": _irreflexive,
    "one_relation_per_pair": _one_relation_per_pair,
}


def _split(
    links: list[Link], keep: Callable[[Link], bool], reason: str
) -> tuple[list[Link], list[Rejection]]:
    return [link for link in links if keep(link)], [
        Rejection(link, reason) for link in links if not keep(link)
    ]


def _system(rules: RuleSet, kind: str, relations: tuple[RelationRule, ...]) -> str:
    label = rules.kinds[kind]
    lines = [
        f"회의에서 방금 확정된 새 명제({label})가 기존 명제와 어떻게 이어지는지 아래 질문에 각각 답합니다.",
        "질문마다 해당 후보 번호를 고르고, 해당하는 후보가 없으면 빈 배열로 답합니다.",
        "후보는 질문마다 따로 번호가 붙습니다. 그 질문의 후보 번호만 씁니다.",
        "",
    ]
    for index, rule in enumerate(relations, start=1):
        lines += [
            f"{index}. {rule.field}: {rule.question}",
            f"   성립: {rule.holds}",
            f"   불성립: {rule.not_holds}",
        ]
    return "\n".join(lines)


def _user(
    rules: RuleSet,
    source: NewProposition,
    relations: tuple[RelationRule, ...],
    candidates: Mapping[str, tuple[str, ...]],
    propositions: Mapping[str, Proposition],
    edges: Sequence[Edge],
) -> str:
    rows = [f"새 {rules.kinds[source.kind]}: {source.content}", f"근거 발화: {source.utterance}"]
    if context := source.context[-rules.context_lines :] if rules.context_lines else ():
        rows += ["앞 맥락:", *(f"  {line}" for line in context)]
    for rule in relations:
        target_labels = "·".join(rules.kinds[kind] for kind in sorted(rule.targets))
        rows += ["", f"[{rule.field}] {target_labels} 후보"]
        if not candidates[rule.field]:
            rows.append("  (후보 없음)")
        for number, item in enumerate(candidates[rule.field], start=1):
            rows.append(f"  {number}. {propositions[item].content}")
            if rules.show_graph_path and (path := _path_line(item, propositions, edges)):
                rows.append(f"     {path}")
    return "\n".join(rows)


def _path_line(
    item: str, propositions: Mapping[str, Proposition], edges: Sequence[Edge]
) -> str | None:
    """후보에 들어오는 간선 하나를 사람이 읽는 줄로 씁니다. 없으면 나가는 간선을 씁니다."""
    incoming = next((edge for edge in edges if edge.target == item), None)
    if incoming is not None:
        return f"← {incoming.kind} ← {propositions[incoming.source].content}"
    outgoing = next((edge for edge in edges if edge.source == item), None)
    if outgoing is not None:
        return f"→ {outgoing.kind} → {propositions[outgoing.target].content}"
    return None


def _schema(rules: RuleSet, kind: str, relations: tuple[RelationRule, ...]) -> dict[str, Any]:
    numbers = [str(number) for number in range(1, rules.max_candidates + 1)]
    properties = {
        rule.field: {
            "type": "array",
            "items": {"type": "string", "enum": numbers},
            "maxItems": rule.max_targets,
        }
        for rule in relations
    }
    return {
        "name": f"relation_links_{kind.lower()}_{'_'.join(rule.field for rule in relations)}"[:64],
        "strict": True,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }
