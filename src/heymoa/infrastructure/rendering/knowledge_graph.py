"""탐색 결과를 모델이 읽는 문장으로 옮깁니다.

관계의 source 는 나중 승인 항목이고 target 은 그것이 가리킨 이전 항목입니다. `source → target`
화살표를 그대로 보이면 모델이 시간순으로 읽어 이력을 거꾸로 말해서, 관계마다 방향의 뜻을 말로 씁니다.

관계와 사슬 문장의 번호 옆에는 항목 내용 첫머리를 붙입니다. 번호만 이은 줄은 모델이 답에 그대로
옮기고, 사용자에게 흘릴 때 번호가 걷혀 내용 없는 「→ → →」 가 됩니다.
"""

from collections.abc import Callable, Sequence

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_analysis.input import (
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_knowledge import KnowledgeReadError, KnowledgeReadFailure
from heymoa.application.services.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.observability.project_knowledge import record_clipped
from heymoa.infrastructure.rendering.project_knowledge import render_line

__all__ = ["render_traversal"]

type _Label = Callable[[ApprovedReference], str]

_STATE = {True: "현재", False: "이력"}

_SENTENCES = {
    ProjectRelationKind.COMPLETES: "{new} 에 따라 할 일 {old} 완료",
    ProjectRelationKind.CANCELS: "{new} 에 따라 할 일 {old} 취소",
    ProjectRelationKind.COEXISTS: "{new}·{old} 함께 유효",
    ProjectRelationKind.CONFLICTS_WITH: "{new}·{old} 서로 충돌",
    ProjectRelationKind.MENTIONS: "나중 {new} 에서 이전 {old} 를 다시 언급",
}
"""이전 항목을 끝내지 않는 관계의 문장입니다. 끝내는 관계(대체·보강)는 이전 → 나중으로 씁니다."""


def render_traversal(
    value: TraversalResult,
    project_id: str,
    limit: int,
    item_chars: int,
    references: ChatReferences,
) -> str:
    """탐색 결과를 예산 안의 문장으로 만듭니다.

    예산을 넘으면 **뒤쪽 관계부터** 뺍니다. 관계는 발견 순서라 뒤쪽이 더 깊은 단계이고,
    항목은 남은 관계가 가리키는 것만 실어 그래프가 끊기지 않게 합니다. 뺀 수를 알리고
    일부라고도 밝힙니다 — 탐색이 다 읽었어도 모델이 본 것은 일부입니다. 관계를 하나도 못
    실으면 빈 그래프 대신 실패입니다.
    """

    def label(reference: ApprovedReference) -> str:
        handle = KnowledgeHandle(project_id, value.approval_version, reference)
        return f"[{references.items.label_of(handle)}]"

    contents = {item.reference: item.content for item in value.items}

    def named(reference: ApprovedReference) -> str:
        content = contents[reference]
        brief = content[:item_chars] + "…" if len(content) > item_chars else content
        return f"{label(reference)} {brief}"

    version = value.approval_version
    for count in range(len(value.relations), 0 if value.relations else -1, -1):
        relations = value.relations[:count]
        touched = {end for relation in relations for end in (relation.source, relation.target)}
        items = [item for item in value.items if item.reference in touched]
        # 번호는 처음 보인 순서로 매겨집니다. 항목 → 관계 → 못 읽은 항목 순으로 불러 번호를 지킵니다.
        item_lines = [_item_line(item, project_id, version, references) for item in items]
        current = {item.reference: item.current for item in items}
        relation_lines = [_relation_line(each, current, named, references) for each in relations]
        unread = [label(reference) for reference in value.unread]
        lines = [
            *_status(value, unread, len(value.relations) - count),
            "# 항목",
            *item_lines,
            "# 관계",
            *(relation_lines or ["(이어진 관계가 없습니다)"]),
            *_chains(relations, named),
        ]
        text = "\n".join(lines)
        if len(text) <= limit:
            record_clipped("traversal", len(value.relations) - count)
            return text
    raise KnowledgeReadError(KnowledgeReadFailure.GRAPH_TOO_LARGE)


def _status(value: TraversalResult, unread: Sequence[str], omitted: int) -> list[str]:
    """머리 문장입니다. 일부만 실었으면 맨 앞에서 밝혀 모델이 없다고 단정하지 않게 합니다."""
    if not value.outcome.is_partial and not omitted:
        return [f"탐색 결과: {value.outcome} — 끝까지 읽었습니다."]
    lines = [
        f"탐색 결과: {value.outcome} — 일부입니다. "
        "이어진 것이 더 있을 수 있으니 없다고 하지 않고 어디까지 확인했는지 밝힙니다."
    ]
    if unread:
        lines.append(
            f"더 따라가지 못한 항목: {', '.join(unread)} — 그 번호를 start 로 다시 탐색하면 이어 읽습니다."
        )
    if omitted:
        lines.append(f"결과가 길어 뒤쪽 관계 {omitted}개를 뺐습니다.")
    return lines


def _item_line(
    item: ApprovedItem, project_id: str, approval_version: int, references: ChatReferences
) -> str:
    line = render_line(item, project_id, approval_version, references)
    evidence = ", ".join(references.evidence.label_of(each) for each in item.evidence)
    cited = f" · 근거 {evidence}" if evidence else ""
    return f"{line}{cited} · {_STATE[item.current]}"


def _relation_line(
    relation: ApprovedRelation,
    current: dict[ApprovedReference, bool],
    label: _Label,
    references: ChatReferences,
) -> str:
    """관계 한 줄입니다. 나중 항목(source)과 이전 항목(target)을 말로 가릅니다."""
    new, old = label(relation.source), label(relation.target)
    kind = _known_kind(relation.kind)
    if kind is None:
        sentence = f"{relation.label}({relation.kind}): {new} 에서 {old} 로 이어짐"
    elif kind.definition.ends_target:
        sentence = (
            f"{kind.definition.label}: {old} 이전({_STATE[current[relation.target]]}) → "
            f"{new} 나중({_STATE[current[relation.source]]})"
        )
    else:
        sentence = f"{kind.definition.label}: " + _SENTENCES[kind].format(new=new, old=old)
    parts = [
        f"- [{references.relations.label_of(relation.id)}] {sentence}. 이유: {relation.reason}"
    ]
    if relation.conditions:
        parts.append(f"조건: {relation.conditions}")
    if relation.evidence:
        parts.append(
            "근거 " + ", ".join(references.evidence.label_of(e) for e in relation.evidence)
        )
    return " · ".join(parts)


def _chains(relations: Sequence[ApprovedRelation], label: _Label) -> list[str]:
    """대체·보강이 둘 이상 이어지면 오래된 것부터 한 줄로 늘어놓습니다."""
    newer: dict[ApprovedReference, list[ApprovedReference]] = {}
    for relation in relations:
        kind = _known_kind(relation.kind)
        if kind is not None and kind.definition.ends_target:
            newer.setdefault(relation.target, []).append(relation.source)
    replaced = {each for news in newer.values() for each in news}
    paths = [path for root in newer if root not in replaced for path in _paths(root, newer)]
    long_paths = [path for path in paths if len(path) > 2]
    if not long_paths:
        return []
    return [
        "# 대체 사슬 (오래된 것부터, 맨 뒤가 가장 나중입니다)",
        *("- " + " → ".join(label(each) for each in path) for path in long_paths),
    ]


def _paths(
    start: ApprovedReference, newer: dict[ApprovedReference, list[ApprovedReference]]
) -> list[list[ApprovedReference]]:
    """`start` 에서 나중 항목으로 이어지는 경로마다 하나입니다. 되돌아오는 고리는 끊습니다."""
    found: list[list[ApprovedReference]] = []
    stack = [[start]]
    while stack:
        path = stack.pop()
        nexts = [each for each in newer.get(path[-1], []) if each not in path]
        if not nexts:
            found.append(path)
        stack.extend([*path, each] for each in reversed(nexts))
    return found


def _known_kind(kind: str) -> ProjectRelationKind | None:
    """관계 종류는 계약상 열린 문자열입니다. 모르는 종류는 서버의 이름으로만 씁니다."""
    try:
        return ProjectRelationKind(kind)
    except ValueError:
        return None
