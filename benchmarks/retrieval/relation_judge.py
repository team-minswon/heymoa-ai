"""관계 호출 R의 검색칸·프롬프트·출력 스키마·채점입니다. 실험 ② 전용입니다."""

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

# APP-601 `meeting_relation_candidate.py` @ 8598507c 의 정의·반례 문장입니다.
_DEFINITIONS = {
    "SUPPORTS": (
        "출발 명제가 도착 명제를 믿거나 채택할 이유를 제공합니다.",
        "같은 대상을 언급하거나 단순히 찬성한 말은 근거가 아닙니다.",
    ),
    "CHALLENGES": (
        "출발 명제가 도착 명제의 사실성이나 적용 가능성에 반대 근거를 제시합니다.",
        "함께 성립 가능한 다른 관점이나 선호 차이는 반대 근거가 아닙니다.",
    ),
    "EXPLAINS": (
        "출발 명제가 도착 사건이나 상태가 발생한 원인 또는 이유를 설명합니다.",
        "해결 행동, 추가 예시, 시간상 선행만으로는 원인 설명이 아닙니다.",
    ),
    "ADDRESSES": (
        "출발 명제가 도착 문제나 질문에 대한 대응, 결정, 행동 또는 답을 제시합니다.",
        "원인 설명이나 같은 주제 언급은 대응이 아니며 대상을 자동으로 닫지 않습니다.",
    ),
    "IMPLEMENTS": (
        "출발 할 일이 도착 결정을 실제로 수행합니다.",
        "조사 작업이나 같은 주제의 별도 작업은 결정 실행이 아닙니다.",
    ),
    "UPDATES": (
        "출발 현황이 도착 결정, 문제 또는 할 일의 최신 진행이나 결과를 알립니다.",
        "실행 계획이나 별개 상태 보고는 갱신이 아니며 대상을 자동 완료하지 않습니다.",
    ),
}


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
    for kind in relation_kinds():
        sources, targets = relation_kinds()[kind]
        definition, counter = _DEFINITIONS[kind]
        lines.append(
            f"- {kind} ({'·'.join(sorted(sources))} → {'·'.join(sorted(targets))}): "
            f"{definition} 반례: {counter}"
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
