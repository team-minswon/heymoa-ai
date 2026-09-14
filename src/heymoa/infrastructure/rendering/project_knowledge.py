"""승인 지식을 모델이 읽는 텍스트로 옮깁니다. id 는 안 보이고 번호표(`K`·`R`·`E`)만 보입니다.

항목의 revision 과 프로젝트의 approval_version 은 도구가 서버에 다시 물을 때 필요한 값이지
모델이 판단할 값이 아니라 `KnowledgeHandle` 에 숨깁니다. 모델은 번호만 옮깁니다.
"""

import json
from collections.abc import Callable

from heymoa.application.dto.knowledge_summary import KnowledgeSummary
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_analysis.summary import ApprovedSource, DescriptionSource
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgeItem,
    KnowledgeItems,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelation,
)
from heymoa.application.services.chat_references import ChatReferences, KnowledgeHandle
from heymoa.infrastructure.observability.project_knowledge import record_clipped
from heymoa.infrastructure.rendering.notes import project_label
from heymoa.infrastructure.rendering.project_assignee import render_due, render_project_assignee

__all__ = [
    "EMPTY_KNOWLEDGE",
    "index",
    "index_unavailable",
    "render_item",
    "render_items",
    "render_relation",
    "render_summary",
    "render_unit",
]

EMPTY_KNOWLEDGE = "(승인된 항목이 아직 없습니다)"


def index(project_id: str, value: KnowledgeItems, references: ChatReferences) -> str:
    """선택 프로젝트의 현재 승인 항목을 한 줄씩 싣습니다. 턴 앞에 코드가 넣는 근거입니다."""
    lines = [
        f"- [{_label(item.reference, project_id, value.approval_version, references)}] "
        f"[{item.kind}] {item.content}"
        for item in value.page.items
    ] or [EMPTY_KNOWLEDGE]
    if value.page.more and value.page.items:
        last = _label(
            value.page.items[-1].reference, project_id, value.approval_version, references
        )
        lines.append(
            f"(더 있습니다 — project_knowledge_list 에 "
            f"project={references.projects.label_of(project_id)}, after={last})"
        )
    return f"# 선택 프로젝트 {project_label(project_id, references)} 의 승인 항목\n" + "\n".join(
        lines
    )


def index_unavailable(
    project_id: str, code: KnowledgeReadFailure, references: ChatReferences
) -> str:
    """읽기 실패를 빈 목록으로 숨기지 않습니다. 모델이 '없다' 와 '못 읽었다' 를 가르게 합니다."""
    return (
        f"# 선택 프로젝트 {project_label(project_id, references)} 의 승인 항목\n"
        f"(읽지 못했습니다: {code})"
    )


def render_items(
    value: KnowledgeItems, project_id: str, limit: int, references: ChatReferences
) -> str:
    for count in range(len(value.page.items), -1, -1):
        if count == 0 and value.page.items:
            break
        body = {
            "items": _page(
                value.page,
                count,
                lambda item: render_unit(item, project_id, value.approval_version, references),
                lambda item: _label(item.reference, project_id, value.approval_version, references),
            )
        }
        text = _json(body)
        if len(text) <= limit:
            record_clipped("items", len(value.page.items) - count)
            return text
    raise KnowledgeReadError(KnowledgeReadFailure.ITEM_TOO_LARGE)


def render_item(
    value: KnowledgeItem, project_id: str, limit: int, references: ChatReferences
) -> str:
    relations = len(value.relations.items) if value.relations else 0
    evidence = len(value.evidence.items) if value.evidence else 0
    version = value.approval_version
    while True:
        body = {
            "item": render_unit(value.item, project_id, version, references),
            "relations": _optional_page(
                value.relations,
                relations,
                lambda x: render_relation(x.relation, project_id, version, references, x.current),
                lambda x: references.relations.label_of(x.relation.id),
            ),
            "evidence": _optional_page(
                value.evidence,
                evidence,
                lambda x: _evidence(x, references),
                lambda x: references.evidence.label_of(x.id),
            ),
        }
        text = _json(body)
        if len(text) <= limit:
            record_clipped("relations", _dropped(value.relations, relations))
            record_clipped("evidence", _dropped(value.evidence, evidence))
            return text
        # 조회한 양쪽에 적어도 한 항목을 남겨, 빈 페이지로 제자리 재요청하지 않습니다.
        if relations <= 1 and evidence <= 1:
            raise KnowledgeReadError(KnowledgeReadFailure.ITEM_TOO_LARGE)
        relation_size = len(_json(body["relations"])) if relations > 1 else -1
        evidence_size = len(_json(body["evidence"])) if evidence > 1 else -1
        if relation_size >= evidence_size:
            relations -= 1
        else:
            evidence -= 1


def render_summary(
    value: KnowledgeSummary, project_id: str, limit: int, references: ChatReferences
) -> str:
    """개념 요약입니다. 출처의 승인 항목도 번호를 받아 상세·탐색 도구로 이어집니다.

    요약이 만들어진 승인 버전으로 번호를 매깁니다 — 출처의 revision 이 그 버전의 것이라
    현재 버전으로 읽으면 다른 revision 을 가리킬 수 있습니다. stale 이면 모델이 이력으로 씁니다.
    """
    result = value.result
    body = {
        "status": value.status,
        "stale": value.stale,
        "description_revision": value.description_revision,
        "approval_version": value.approval_version,
        "generation": None
        if value.generation is None
        else {
            "description_revision": value.generation.description_revision,
            "approval_version": value.generation.approval_version,
            "error": value.generation.error,
            "unavailable_reason": value.generation.unavailable_reason,
        },
        "result": None
        if result is None
        else {
            "description_revision": result.description_revision,
            "approval_version": result.approval_version,
            "criteria": result.criteria,
            "statements": [
                {
                    "section": statement.section,
                    "title": statement.title,
                    "explanation": statement.explanation,
                    "sources": [
                        _source(source, project_id, result.approval_version, references)
                        for source in statement.sources
                    ],
                }
                for statement in result.statements
            ],
        },
    }
    text = _json(body)
    if len(text) > limit:
        raise KnowledgeReadError(KnowledgeReadFailure.SUMMARY_TOO_LARGE)
    return text


def _source(
    source: DescriptionSource | ApprovedSource,
    project_id: str,
    approval_version: int,
    references: ChatReferences,
) -> dict[str, object]:
    if isinstance(source, DescriptionSource):
        return {"type": "DESCRIPTION", "revision": source.revision}
    return {
        "type": "APPROVED",
        "item": _label(source.item, project_id, approval_version, references),
        "evidence": [references.evidence.label_of(each) for each in source.evidence],
    }


def render_unit(
    item: ApprovedItem, project_id: str, approval_version: int, references: ChatReferences
) -> dict[str, object]:
    """승인 항목 하나입니다. 목록·상세·탐색이 같은 모양을 씁니다."""
    return {
        "number": _label(item.reference, project_id, approval_version, references),
        "kind": item.kind,
        "content": item.content,
        "current": item.current,
        "task_status": item.task_status,
        "assignee": render_project_assignee(item.assignee),
        "due": render_due(item.due),
        "evidence": [references.evidence.label_of(each) for each in item.evidence],
    }


def render_relation(
    relation: ApprovedRelation,
    project_id: str,
    approval_version: int,
    references: ChatReferences,
    current: bool = True,
) -> dict[str, object]:
    """관계 하나입니다. 양 끝점은 항목 번호라 모델이 그대로 상세·탐색에 넘길 수 있습니다."""
    return {
        "number": references.relations.label_of(relation.id),
        "source": _label(relation.source, project_id, approval_version, references),
        "target": _label(relation.target, project_id, approval_version, references),
        "kind": relation.kind,
        "label": relation.label,
        "reason": relation.reason,
        "conditions": relation.conditions,
        "evidence": [references.evidence.label_of(each) for each in relation.evidence],
        "current": current,
    }


def _evidence(value: ApprovedEvidence, references: ChatReferences) -> dict[str, object]:
    return {
        "number": references.evidence.label_of(value.id),
        "note": references.notes.label_of(str(value.note_id)),
        "text": value.text,
    }


def _dropped(
    value: KnowledgeEntries[ApprovedEvidence] | KnowledgeEntries[KnowledgeRelation] | None,
    kept: int,
) -> int:
    return 0 if value is None else len(value.items) - kept


def _label(
    reference: ApprovedReference, project_id: str, approval_version: int, references: ChatReferences
) -> str:
    return references.items.label_of(KnowledgeHandle(project_id, approval_version, reference))


def _optional_page[T: (ApprovedItem, ApprovedEvidence, KnowledgeRelation)](
    value: KnowledgeEntries[T] | None,
    count: int,
    render: Callable[[T], dict[str, object]],
    label: Callable[[T], str],
) -> dict[str, object] | None:
    return None if value is None else _page(value, count, render, label)


def _page[T: (ApprovedItem, ApprovedEvidence, KnowledgeRelation)](
    value: KnowledgeEntries[T],
    count: int,
    render: Callable[[T], dict[str, object]],
    label: Callable[[T], str],
) -> dict[str, object]:
    """이어 읽을 자리는 실제로 보여준 마지막 것의 번호입니다. 안 보인 것은 번호가 없습니다."""
    selected = value.items[:count]
    shortened = count < len(value.items)
    has_more = shortened or value.more
    return {
        "items": [render(item) for item in selected],
        "has_more": has_more,
        "next_after": label(selected[-1]) if has_more and selected else None,
    }


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
