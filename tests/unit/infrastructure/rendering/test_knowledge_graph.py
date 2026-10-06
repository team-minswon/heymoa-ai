from dataclasses import replace

from heymoa.application.dto.knowledge_graph import TraversalResultDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedRelationDto
from heymoa.application.services.chat.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.infrastructure.rendering.knowledge_graph import render_hop
from tests.unit.application.knowledge_graph.graph_double import PROJECT, item, relation

START, NEAR, FAR = item(1, content="출발"), item(2, content="가까움"), item(3, content="멂")


def result(
    *relations: ApprovedRelationDto, outcome: TraversalOutcome = TraversalOutcome.COMPLETE
) -> TraversalResultDto:
    touched = {end for each in relations for end in (each.source, each.target)}
    items = tuple(each for each in (START, NEAR, FAR) if each.reference in touched)
    unread = (item(9).reference,) if outcome.is_partial else ()
    return TraversalResultDto(4, outcome, items, relations, unread, 1, 1, 1, 1)


def replaced(id: int, newer: ApprovedItemDto, older: ApprovedItemDto) -> ApprovedRelationDto:
    return replace(relation(id, newer, older), kind="REPLACES", label="대체")


def _render(value: TraversalResultDto, ranked: tuple[ApprovedItemDto, ...], total: int = 2) -> str:
    references = ChatReferences()
    references.items.label_of(KnowledgeHandle(str(PROJECT), 4, START.reference))
    return render_hop(
        value, [each.reference for each in ranked], total, str(PROJECT), 80, references
    )


def test_이웃은_받은_순서로_서고_줄_아래에_출발_항목과_잇는_관계가_붙습니다() -> None:
    text = _render(result(relation(10, START, FAR), relation(11, START, NEAR)), (NEAR, FAR))

    assert [line[:6] for line in text.splitlines()[1:]] == ["- [K2]", "  - [R", "- [K3]", "  - [R"]


def test_줄인_이웃은_전체_수를_머리에_밝힙니다() -> None:
    text = _render(result(relation(10, START, FAR), relation(11, START, NEAR)), (NEAR,))

    assert text.splitlines()[0] == "직접 이어진 이웃 2개 중 찾는 것과 가까운 1개입니다."


def test_서버_상한에_잘렸으면_더_있을_수_있다고_밝힙니다() -> None:
    value = result(relation(10, START, NEAR), outcome=TraversalOutcome.RELATION_LIMIT)

    assert "다 읽지 못했으니" in _render(value, (NEAR,), 1)


def test_대체_관계는_이전_항목에서_나중_항목으로_읽힙니다() -> None:
    """서버 관계의 source 는 나중 항목입니다. 화살표를 시간순으로 읽으면 이력이 거꾸로 됩니다."""
    old = replace(NEAR, current=False)
    value = TraversalResultDto(
        4, TraversalOutcome.COMPLETE, (START, old), (replaced(10, START, old),), (), 1, 1, 1, 1
    )

    assert "[K2] 가까움 이전(이력) → [K1] 출발 나중(현재)" in _render(value, (old,), 1)


def test_관계가_없으면_없다고_답합니다() -> None:
    value = TraversalResultDto(4, TraversalOutcome.NO_RELATIONS, (), (), (), 1, 1, 1, 1)

    assert _render(value, (), 0) == "이 항목들에 이어진 관계가 없습니다."


def test_이유가_없는_관계는_이유_칸을_싣지_않습니다() -> None:
    """회의에서 확정된 관계는 이유가 없습니다. 빈 칸을 「이유: None」 으로 보이지 않습니다."""
    unexplained = replace(relation(10, START, NEAR), reason=None)

    assert "이유" not in _render(result(unexplained), (NEAR,), 1)


def test_이웃마다_자기와_잇는_관계만_받은_순서대로_붙습니다() -> None:
    """관계 10·12 는 가까움에, 11 은 멂에 닿습니다. 관계 순서대로 각 이웃 아래에 서고 번호는 실린 순서입니다."""
    text = _render(
        result(relation(10, START, NEAR), relation(11, START, FAR), relation(12, NEAR, START)),
        (NEAR, FAR),
    )
    assert [line.split("]")[0] for line in text.splitlines()[1:]] == [
        "- [K2",
        "  - [R1",
        "  - [R2",
        "- [K3",
        "  - [R3",
    ]
