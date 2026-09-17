"""관계 호출 R의 검색칸·프롬프트·출력 스키마·채점입니다. 실험 ②의 기준선(관계 여섯을 한 프롬프트에)입니다."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.retrieval.relation import (
    Edge,
    Proposition,
    RelationQuery,
    allowed_target_kinds,
    graph_neighbors,
    relation_kinds,
    weighted_rrf,
)
from benchmarks.retrieval.relation_rules import default_rule_set

__all__ = [
    "JudgeGrade",
    "build_shortlist",
    "grade_links",
    "output_schema",
    "render_input",
    "system_prompt",
]

type Ranking = tuple[str, ...]

MAX_SLOTS = 10
"""검색칸 8 + 그래프 이웃 2입니다. 스키마 enum 상한이라 cycle마다 같아야 합니다."""
_BASE_SLOTS = 8
_GRAPH_SLOTS = 2
_RRF_K = 60
_MAX_LINKS = 3


@dataclass(frozen=True, slots=True)
class JudgeGrade:
    """호출 하나의 채점입니다. 정답 외 간선은 합성 정답이 불완전해 오답으로 세지 않습니다."""

    parsed: bool
    answered: bool
    target_in_shortlist: bool
    hit_strict: bool
    hit_target: bool
    links: int
    gold_links: int
    other_links: int
    violations: tuple[str, ...]


def build_shortlist(
    query: RelationQuery,
    rankings: Sequence[Ranking],
    kinds: Mapping[str, str],
    note_members: frozenset[str],
    edges: Sequence[Edge],
) -> Ranking:
    """실험 ①이 고른 구성입니다. 노트 범위·종류 필터·RRF 상위 8 뒤에 정방향 그래프 이웃 2칸."""
    allowed = allowed_target_kinds(query.kind)

    def eligible(item: str) -> bool:
        return item in note_members and kinds[item] in allowed

    fused = tuple(
        item
        for item in weighted_rrf(tuple((ranking, 1.0) for ranking in rankings), _RRF_K)
        if eligible(item)
    )
    base = fused[:_BASE_SLOTS]
    extra = [
        item
        for item in graph_neighbors(base[:3], edges, 2, "forward")
        if eligible(item) and item not in base
    ][:_GRAPH_SLOTS]
    return (*base, *extra)


def system_prompt() -> str:
    """cycle마다 같은 고정 지시입니다. 동적 입력은 `render_input`이 따로 냅니다."""
    lines = [
        "회의에서 방금 확정된 새 명제가 기존 명제와 어떤 의미 관계를 맺는지 판정합니다.",
        "",
        "규칙",
        "- 새 명제(P)마다 links 항목을 하나씩 냅니다. 관계가 없으면 to를 빈 배열로 둡니다. 관계 없음은 정상 결과입니다.",
        "- 관계는 출발이 새 명제, 도착이 기존 명제(S)입니다. 입력에 있는 S 번호만 씁니다.",
        "- 같은 주제이거나 같은 단어를 쓴다는 이유만으로 관계를 만들지 않습니다.",
        "- 한 쌍에는 가장 구체적인 관계 하나만 씁니다. 여러 도착점과 각각 관계를 맺을 수는 있습니다.",
        "- 관계는 상태를 바꾸지 않습니다. ADDRESSES가 이슈를 닫지 않고, UPDATES가 할 일을 완료하지 않습니다.",
        "",
        "관계 (출발 종류 → 도착 종류)",
    ]
    for rule in default_rule_set().relations:
        lines.append(
            f"- {rule.name} ({'·'.join(sorted(rule.sources))} → {'·'.join(sorted(rule.targets))}): "
            f"{rule.definition} 반례: {rule.counter_example}"
        )
    return "\n".join(lines)


def render_input(
    draft: str, query: RelationQuery, slots: Ranking, propositions: Mapping[str, Proposition]
) -> str:
    """새 명제 하나와 근거 발화, 검색칸을 번호로 적습니다."""
    rows = [
        "새 명제",
        f"P1 [{query.kind}] {draft}",
        f"  근거 발화: {query.utterance}",
        "",
        "기존 명제",
    ]
    rows += [
        f"S{index} [{propositions[item].kind}] {propositions[item].content}"
        for index, item in enumerate(slots, start=1)
    ]
    return "\n".join(rows)


def output_schema(with_analysis: bool) -> dict[str, Any]:
    """정책 상한만으로 만든 상수 스키마입니다."""
    link = _object(
        {
            "id": {"type": "string", "enum": [f"S{index}" for index in range(1, MAX_SLOTS + 1)]},
            "kind": {"type": "string", "enum": list(relation_kinds())},
        }
    )
    entry = _object(
        {
            "from": {"type": "string", "enum": ["P1"]},
            "to": {"type": "array", "items": link, "maxItems": _MAX_LINKS},
        }
    )
    properties: dict[str, Any] = {"analysis": {"type": "string"}} if with_analysis else {}
    properties["links"] = {"type": "array", "items": entry, "maxItems": 1}
    return {"name": "relation_links", "strict": True, "schema": _object(properties)}


def grade_links(
    raw: str | None,
    query: RelationQuery,
    slots: Ranking,
    kinds: Mapping[str, str],
) -> JudgeGrade:
    """모델 출력을 전역 id로 되돌려 정답·공리와 대조합니다."""
    in_shortlist = bool(query.targets & set(slots))
    try:
        body = json.loads(raw or "")
        entries = [item for item in body["links"] if item["from"] == "P1"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return JudgeGrade(False, False, in_shortlist, False, False, 0, 0, 0, ())
    pairs = [
        (slots[int(link["id"][1:]) - 1], link["kind"])
        for entry in entries
        for link in entry["to"]
        if int(link["id"][1:]) <= len(slots)
    ]
    unknown = sum(int(link["id"][1:]) > len(slots) for entry in entries for link in entry["to"])
    violations = ["UNKNOWN_SLOT"] * unknown
    violations += [
        "ENDPOINT_KIND"
        for target, kind in pairs
        if kinds[target] not in relation_kinds()[kind][1]
        or query.kind not in relation_kinds()[kind][0]
    ]
    targets = [target for target, _ in pairs]
    violations += ["DISJOINT_KINDS"] * (len(targets) - len(set(targets)))
    gold = [pair for pair in pairs if pair[0] in query.targets and pair[1] == query.relation]
    return JudgeGrade(
        parsed=True,
        answered=bool(entries),
        target_in_shortlist=in_shortlist,
        hit_strict=bool(gold),
        hit_target=any(target in query.targets for target in targets),
        links=len(pairs),
        gold_links=len(gold),
        other_links=sum(target not in query.targets for target in targets),
        violations=tuple(violations),
    )


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
