"""한 걸음 탐색 결과를 모델이 읽는 문장으로 옮깁니다.

관계의 source 는 나중 승인 항목이고 target 은 그것이 가리킨 이전 항목입니다. `source → target`
화살표를 그대로 보이면 모델이 시간순으로 읽어 이력을 거꾸로 말해서, 관계마다 방향의 뜻을 말로 씁니다.

관계 문장의 번호 옆에는 항목 내용 첫머리를 붙입니다. 번호만 이은 줄은 모델이 답에 그대로
옮기고, 사용자에게 흘릴 때 번호가 걷혀 내용 없는 「→ → →」 가 됩니다.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace

from heymoa.application.dto.knowledge_graph import TraversalResultDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.services.chat.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.rendering.project_knowledge import render_line

__all__ = ["render_hop"]

type _Label = Callable[[ApprovedReferenceDto], str]

_STATE = {True: "현재", False: "이력"}

_SENTENCES = {
    ProjectRelationKind.COMPLETES: "{new} 에 따라 할 일 {old} 완료",
    ProjectRelationKind.CANCELS: "{new} 에 따라 할 일 {old} 취소",
    ProjectRelationKind.COEXISTS: "{new}·{old} 함께 유효",
    ProjectRelationKind.CONFLICTS_WITH: "{new}·{old} 서로 충돌",
    ProjectRelationKind.MENTIONS: "나중 {new} 에서 이전 {old} 를 다시 언급",
}
"""이전 항목을 끝내지 않는 관계의 문장입니다. 끝내는 관계(대체·보강)는 이전 → 나중으로 씁니다."""


def render_hop(
    value: TraversalResultDto,
    ranked: Sequence[ApprovedReferenceDto],
    total: int,
    project_id: str,
    item_chars: int,
    references: ChatReferences,
) -> str:
    """한 걸음 이웃을 받은 순서(찾는 것과 가까운 순)로 싣고, 이웃마다 시작 항목과 잇는 관계를 바로 아래 둡니다.

    항목 줄의 내용은 첫 줄을 `item_chars` 까지만 싣습니다. 전문은 `workspace_project_item` 가 읽습니다.

    Args:
        ranked: 실을 이웃입니다. 이미 정책 수로 줄인 것입니다.
        total: 줄이기 전 이웃 수입니다. 실은 수와 다르면 그 사실을 머리에 밝힙니다.

    Raises:
        ValueError: 승인 버전을 고정하지 않은 탐색일 때. 항목 번호가 그 버전으로 다시 읽기 때문입니다.
    """
    items = {item.reference: item for item in value.items}
    version = value.approval_version
    if version is None:
        raise ValueError("채팅 탐색은 승인 버전을 고정해 읽어야 합니다")

    def named(reference: ApprovedReferenceDto) -> str:
        handle = KnowledgeHandle(project_id, version, reference)
        line = _first_line(items[reference].content, item_chars)
        return f"[{references.named(references.items.label_of(handle), line)}] {line}"

    current = {item.reference: item.current for item in value.items}
    touching: dict[ApprovedReferenceDto, list[ApprovedRelationDto]] = {}
    for each in value.relations:
        for end in (each.source, each.target):
            touching.setdefault(end, []).append(each)
    lines = [_hop_status(value, len(ranked), total)]
    for reference in ranked:
        brief = replace(items[reference], content=_first_line(items[reference].content, item_chars))
        lines.append(_item_line(brief, project_id, version, references))
        lines += [
            "  " + _relation_line(each, current, named, references)
            for each in touching.get(reference, ())
        ]
    return "\n".join(lines)


def _hop_status(value: TraversalResultDto, shown: int, total: int) -> str:
    """머리 문장입니다. 서버 상한에 잘렸거나 이웃을 줄였으면 맨 앞에서 밝혀 없다고 단정하지 않게 합니다."""
    if not total:
        return "이 항목들에 이어진 관계가 없습니다."
    head = f"직접 이어진 이웃 {total}개 중 찾는 것과 가까운 {shown}개입니다."
    if value.outcome.is_partial and value.outcome is not TraversalOutcome.DEPTH_LIMIT:
        head += " 서버 상한에 걸려 직접 관계를 다 읽지 못했으니 이어진 것이 더 있을 수 있습니다."
    return head


def _first_line(content: str, chars: int) -> str:
    line = content.strip().splitlines()[0] if content.strip() else content
    return line[:chars] + "…" if len(line) > chars else line


def _item_line(
    item: ApprovedItemDto, project_id: str, approval_version: int, references: ChatReferences
) -> str:
    line = render_line(item, project_id, approval_version, references)
    evidence = ", ".join(references.evidence.label_of(each) for each in item.evidence)
    cited = f" · 근거 {evidence}" if evidence else ""
    return f"{line}{cited} · {_STATE[item.current]}"


def _relation_line(
    relation: ApprovedRelationDto,
    current: dict[ApprovedReferenceDto, bool],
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
    reason = f". 이유: {relation.reason}" if relation.reason is not None else ""
    parts = [f"- [{references.relations.label_of(relation.id)}] {sentence}{reason}"]
    if relation.conditions:
        parts.append(f"조건: {relation.conditions}")
    if relation.evidence:
        parts.append(
            "근거 " + ", ".join(references.evidence.label_of(e) for e in relation.evidence)
        )
    return " · ".join(parts)


def _known_kind(kind: str) -> ProjectRelationKind | None:
    """관계 종류는 계약상 열린 문자열입니다. 모르는 종류는 서버의 이름으로만 씁니다."""
    try:
        return ProjectRelationKind(kind)
    except ValueError:
        return None
