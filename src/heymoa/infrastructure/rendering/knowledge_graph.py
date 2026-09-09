import json
from dataclasses import asdict

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_knowledge import KnowledgeReadError, KnowledgeReadFailure

__all__ = ["render_traversal"]


def render_traversal(value: TraversalResult, limit: int) -> str:
    """탐색 결과를 예산 안의 JSON 으로 만듭니다.

    예산을 넘으면 **뒤쪽 관계부터** 뺍니다. 관계는 발견 순서라 뒤쪽이 더 깊은 단계이고,
    항목은 남은 관계가 가리키는 것만 실어 그래프가 끊기지 않게 합니다. 뺀 수는
    `omitted_relations` 로 알려 모델이 depth 나 시작 항목을 줄일 수 있게 합니다.
    """
    for count in range(len(value.relations), -1, -1):
        relations = value.relations[:count]
        touched = {end for relation in relations for end in (relation.source, relation.target)}
        body = {
            "approval_version": value.approval_version,
            "outcome": value.outcome,
            "partial": value.outcome.is_partial,
            "items": [asdict(item) for item in value.items if item.reference in touched],
            "relations": [asdict(relation) for relation in relations],
            "unread": [asdict(reference) for reference in value.unread],
            "omitted_relations": len(value.relations) - count,
            "reads": value.reads,
            "depth": value.depth,
        }
        text = json.dumps(body, ensure_ascii=False, default=str, separators=(",", ":"))
        if len(text) <= limit:
            return text
    raise KnowledgeReadError(KnowledgeReadFailure.GRAPH_TOO_LARGE)
