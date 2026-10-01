from dataclasses import replace

import pytest

from heymoa.application.dto.knowledge_graph import TraversalResult
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedRelation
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


def replaced(id: int, newer: ApprovedItem, older: ApprovedItem) -> ApprovedRelation:
    return replace(relation(id, newer, older), kind="REPLACES", label="대체")


def _render(value: TraversalResult, limit: int, references: ChatReferences | None = None) -> str:
    return render_traversal(value, str(PROJECT), limit, 10, references or ChatReferences())


def _lines(text: str, prefix: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(prefix)]


def test_예산_안이면_관계와_항목을_전부_싣습니다() -> None:
    text = _render(result(), 10000)

    assert (len(_lines(text, "- [K")), len(_lines(text, "- [R")), "뺐습니다" in text) == (
        3,
        2,
        False,
    )


def test_항목과_관계는_id_가_아니라_번호로_보입니다() -> None:
    """모델은 번호를 옮기고 표가 id·revision·승인 버전으로 되돌립니다."""
    references = ChatReferences()

    text = _render(result(), 10000, references)

    assert (_lines(text, "- [R1]") != [], references.items.item_at("K1")) == (
        True,
        KnowledgeHandle(str(PROJECT), 4, TASK.reference),
    )


def test_종료_사유와_더_따라가지_못한_항목을_함께_알립니다() -> None:
    text = _render(result(TraversalOutcome.DEPTH_LIMIT), 10000)

    assert ("DEPTH_LIMIT" in text, "일부" in text, "더 따라가지 못한 항목: [K4]" in text) == (
        True,
        True,
        True,
    )


def test_예산을_넘으면_뒤쪽_관계와_그것만_가리키던_항목을_뺍니다() -> None:
    full = _render(result(), 10000)

    text = _render(result(), len(full) - 1)

    assert (
        [line.split("]")[0] for line in _lines(text, "- [R")],
        [line.split("]")[0] for line in _lines(text, "- [K")],
        "관계 1개를 뺐습니다" in text,
        "일부" in text,
    ) == (["- [R1"], ["- [K1", "- [K2"], True, True)


def test_대체_관계는_이전_항목에서_나중_항목으로_읽힙니다() -> None:
    """서버 관계의 source 는 나중 항목입니다. 화살표를 시간순으로 읽으면 이력이 거꾸로 됩니다."""
    current, old = item(1), replace(item(2), current=False)
    value = TraversalResult(
        4, TraversalOutcome.COMPLETE, (current, old), (replaced(10, current, old),), (), 1, 1, 1, 1
    )

    text = _render(value, 10000)

    assert "[K2] 내용 이전(이력) → [K1] 내용 나중(현재)" in text


def test_대체_사슬은_오래된_것부터_늘어놓습니다() -> None:
    first, second, third = (
        item(1, content="셋째"),
        replace(item(2, content="둘째"), current=False),
        replace(item(3, content="첫째"), current=False),
    )
    chain = (replaced(10, first, second), replaced(11, second, third))
    value = TraversalResult(
        4, TraversalOutcome.COMPLETE, (first, second, third), chain, (), 2, 2, 1, 2
    )

    text = _render(value, 10000)

    assert _lines(text, "- [K3] 첫째 → ") == ["- [K3] 첫째 → [K2] 둘째 → [K1] 셋째"]


def test_사슬과_관계의_번호_옆_내용은_상한까지_자릅니다() -> None:
    """번호만 이으면 모델이 그 줄을 답에 옮기고, 표식 걷기가 번호를 지워 내용이 사라집니다."""
    newer, older = item(1, content="동시 자동화로 바꿉니다"), item(2, content="배포를 연기합니다")
    value = TraversalResult(
        4, TraversalOutcome.COMPLETE, (newer, older), (relation(10, newer, older),), (), 1, 1, 1, 1
    )

    text = _render(value, 10000)

    assert "[K1] 동시 자동화로 바꿉… 에서 [K2] 배포를 연기합니다 로 이어짐" in text


def test_관계를_하나도_못_실으면_빈_그래프_대신_실패입니다() -> None:
    """탐색은 COMPLETE 여도 모델이 본 것이 비었으면 완전한 결과가 아닙니다."""
    single = TraversalResult(
        4, TraversalOutcome.COMPLETE, (TASK, DECISION), (CAUSED,), (), 1, 1, 1, 1
    )
    smallest = len(_render(single, 10000))

    with pytest.raises(KnowledgeReadError, match="GRAPH_TOO_LARGE"):
        _render(result(), smallest - 1)


def test_관계를_다_빼도_예산을_넘으면_실패입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="GRAPH_TOO_LARGE"):
        _render(result(), 10)
