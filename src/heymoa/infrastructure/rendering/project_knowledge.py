import json
from collections.abc import Callable
from dataclasses import asdict

from heymoa.application.dto.knowledge_summary import KnowledgeSummary
from heymoa.application.dto.project_analysis.input import ApprovedEvidence, ApprovedItem
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgeItem,
    KnowledgeItems,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelation,
)
from heymoa.application.identifiers.tsid import Tsid


def render_items(value: KnowledgeItems, limit: int) -> str:
    for count in range(len(value.page.items), -1, -1):
        if count == 0 and value.page.items:
            break
        body = {
            "approval_version": value.approval_version,
            "items": _page(value.page, count, lambda x: x.reference.id),
        }
        text = _json(body)
        if len(text) <= limit:
            return text
    raise KnowledgeReadError(KnowledgeReadFailure.ITEM_TOO_LARGE)


def render_item(value: KnowledgeItem, limit: int) -> str:
    relations = len(value.relations.items) if value.relations else 0
    evidence = len(value.evidence.items) if value.evidence else 0
    while True:
        body = {
            "approval_version": value.approval_version,
            "item": asdict(value.item),
            "relations": _optional_page(value.relations, relations, lambda x: x.relation.id),
            "evidence": _optional_page(value.evidence, evidence, lambda x: x.id),
        }
        text = _json(body)
        if len(text) <= limit:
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


def render_summary(value: KnowledgeSummary, limit: int) -> str:
    text = _json(asdict(value))
    if len(text) > limit:
        raise KnowledgeReadError(KnowledgeReadFailure.SUMMARY_TOO_LARGE)
    return text


def _optional_page[T: (ApprovedItem, ApprovedEvidence, KnowledgeRelation)](
    value: KnowledgeEntries[T] | None, count: int, identity: Callable[[T], Tsid]
) -> dict[str, object] | None:
    return None if value is None else _page(value, count, identity)


def _page[T: (ApprovedItem, ApprovedEvidence, KnowledgeRelation)](
    value: KnowledgeEntries[T], count: int, identity: Callable[[T], Tsid]
) -> dict[str, object]:
    selected = value.items[:count]
    shortened = count < len(value.items)
    after = identity(selected[-1]) if shortened else value.after
    return {
        "items": [asdict(item) for item in selected],
        "has_more": shortened or value.more,
        "next_after_id": str(after) if after is not None else None,
    }


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
