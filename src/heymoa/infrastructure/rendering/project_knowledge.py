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

EMPTY_KNOWLEDGE = "(승인된 항목이 아직 없습니다)"


def index(project_id: str, value: KnowledgeItems) -> str:
    """선택 프로젝트의 현재 승인 항목을 한 줄씩 싣습니다. 턴 앞에 코드가 넣는 근거입니다.

    id 와 revision 을 그대로 적어 모델이 상세·탐색 도구를 부를 때 되짚지 않게 합니다.
    """
    lines = [
        f"- `{item.reference.id}` (revision {item.reference.revision}) [{item.kind}] {item.content}"
        for item in value.page.items
    ] or [EMPTY_KNOWLEDGE]
    if value.page.more and value.page.after is not None:
        lines.append(f"(더 있습니다 — project_knowledge_list 에 after_item_id={value.page.after})")
    return (
        f"# 선택 프로젝트 `{project_id}` 의 승인 항목 (approval_version {value.approval_version})\n"
        + "\n".join(lines)
    )


def index_unavailable(project_id: str, code: KnowledgeReadFailure) -> str:
    """읽기 실패를 빈 목록으로 숨기지 않습니다. 모델이 '없다' 와 '못 읽었다' 를 가르게 합니다."""
    return f"# 선택 프로젝트 `{project_id}` 의 승인 항목\n(읽지 못했습니다: {code})"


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
