import json

import pytest

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_knowledge import KnowledgeReadError
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.infrastructure.rendering.knowledge_graph import render_traversal
from tests.unit.application.knowledge_graph.graph_double import item, relation

TASK, DECISION, ISSUE = item(1), item(2), item(3)
CAUSED = relation(10, TASK, DECISION)
BLOCKED = relation(11, ISSUE, TASK)


def result(outcome: TraversalOutcome = TraversalOutcome.COMPLETE) -> TraversalResult:
    unread = (item(4).reference,) if outcome.is_partial else ()
    return TraversalResult(4, outcome, (TASK, DECISION, ISSUE), (CAUSED, BLOCKED), unread, 2, 1)


def test_예산_안이면_관계와_항목을_전부_싣습니다() -> None:
    body = json.loads(render_traversal(result(), 10000))

    assert (len(body["items"]), len(body["relations"]), body["omitted_relations"]) == (3, 2, 0)


def test_종료_사유와_읽지_못한_항목을_함께_알립니다() -> None:
    body = json.loads(render_traversal(result(TraversalOutcome.DEPTH_LIMIT), 10000))

    assert (body["outcome"], body["partial"], len(body["unread"])) == ("DEPTH_LIMIT", True, 1)


def test_예산을_넘으면_뒤쪽_관계와_그것만_가리키던_항목을_뺍니다() -> None:
    full = render_traversal(result(), 10000)

    body = json.loads(render_traversal(result(), len(full) - 1))

    assert (
        [x["id"] for x in body["relations"]],
        {x["reference"]["id"] for x in body["items"]},
        body["omitted_relations"],
    ) == ([str(CAUSED.id)], {str(TASK.reference.id), str(DECISION.reference.id)}, 1)


def test_관계를_다_빼도_예산을_넘으면_실패입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="GRAPH_TOO_LARGE"):
        render_traversal(result(), 10)
