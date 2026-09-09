import json

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_knowledge import KnowledgeReadError, KnowledgeReadFailure
from heymoa.application.services.chat_references import ChatReferences, KnowledgeHandle
from heymoa.infrastructure.observability.project_knowledge import record_clipped
from heymoa.infrastructure.rendering.project_knowledge import render_relation, render_unit

__all__ = ["render_traversal"]


def render_traversal(
    value: TraversalResult, project_id: str, limit: int, references: ChatReferences
) -> str:
    """탐색 결과를 예산 안의 JSON 으로 만듭니다.

    예산을 넘으면 **뒤쪽 관계부터** 뺍니다. 관계는 발견 순서라 뒤쪽이 더 깊은 단계이고,
    항목은 남은 관계가 가리키는 것만 실어 그래프가 끊기지 않게 합니다. 뺀 수는
    `omitted_relations` 로 알리고 `partial` 도 참이 됩니다 — 탐색이 다 읽었어도 모델이 본 것은
    일부입니다. 관계를 하나도 못 실으면 빈 그래프 대신 실패입니다.
    """
    version = value.approval_version
    for count in range(len(value.relations), 0 if value.relations else -1, -1):
        relations = value.relations[:count]
        touched = {end for relation in relations for end in (relation.source, relation.target)}
        body = {
            "outcome": value.outcome,
            "partial": value.outcome.is_partial or count < len(value.relations),
            "items": [
                render_unit(item, project_id, version, references)
                for item in value.items
                if item.reference in touched
            ],
            "relations": [
                render_relation(relation, project_id, version, references) for relation in relations
            ],
            "unread": [
                references.items.label_of(KnowledgeHandle(project_id, version, reference))
                for reference in value.unread
            ],
            "omitted_relations": len(value.relations) - count,
        }
        text = json.dumps(body, ensure_ascii=False, default=str, separators=(",", ":"))
        if len(text) <= limit:
            record_clipped("traversal", len(value.relations) - count)
            return text
    raise KnowledgeReadError(KnowledgeReadFailure.GRAPH_TOO_LARGE)
