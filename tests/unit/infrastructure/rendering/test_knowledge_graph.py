import json

import pytest

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_knowledge import KnowledgeReadError
from heymoa.application.services.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.infrastructure.rendering.knowledge_graph import render_traversal
from tests.unit.application.knowledge_graph.graph_double import PROJECT, item, relation

TASK, DECISION, ISSUE = item(1), item(2), item(3)
CAUSED = relation(10, TASK, DECISION)
BLOCKED = relation(11, ISSUE, TASK)


def result(outcome: TraversalOutcome = TraversalOutcome.COMPLETE) -> TraversalResult:
    unread = (item(4).reference,) if outcome.is_partial else ()
    return TraversalResult(
        4, outcome, (TASK, DECISION, ISSUE), (CAUSED, BLOCKED), unread, 2, 1, 1, 1
    )


def _render(value: TraversalResult, limit: int, references: ChatReferences | None = None) -> str:
    return render_traversal(value, str(PROJECT), limit, references or ChatReferences())


def test_예산_안이면_관계와_항목을_전부_싣습니다() -> None:
    body = json.loads(_render(result(), 10000))

    assert (len(body["items"]), len(body["relations"]), body["omitted_relations"]) == (3, 2, 0)


def test_항목과_관계는_id_가_아니라_번호로_보입니다() -> None:
    """모델은 번호를 옮기고 표가 id·revision·승인 버전으로 되돌립니다."""
    references = ChatReferences()

    body = json.loads(_render(result(), 10000, references))

    assert (
        body["relations"][0]["source"],
        body["relations"][0]["number"],
        references.items.item_at(body["relations"][0]["source"]),
    ) == ("K1", "R1", KnowledgeHandle(str(PROJECT), 4, TASK.reference))


def test_종료_사유와_읽지_못한_항목을_함께_알립니다() -> None:
    body = json.loads(_render(result(TraversalOutcome.DEPTH_LIMIT), 10000))

    assert (body["outcome"], body["partial"], body["unread"]) == ("DEPTH_LIMIT", True, ["K4"])


def test_예산을_넘으면_뒤쪽_관계와_그것만_가리키던_항목을_뺍니다() -> None:
    full = _render(result(), 10000)

    body = json.loads(_render(result(), len(full) - 1))

    assert (
        [x["number"] for x in body["relations"]],
        {x["number"] for x in body["items"]},
        body["omitted_relations"],
        body["partial"],
    ) == (["R1"], {"K1", "K2"}, 1, True)


def test_관계를_하나도_못_실으면_빈_그래프_대신_실패입니다() -> None:
    """탐색은 COMPLETE 여도 모델이 본 것이 비었으면 완전한 결과가 아닙니다."""
    with pytest.raises(KnowledgeReadError, match="GRAPH_TOO_LARGE"):
        _render(result(), 150)


def test_관계를_다_빼도_예산을_넘으면_실패입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="GRAPH_TOO_LARGE"):
        _render(result(), 10)
