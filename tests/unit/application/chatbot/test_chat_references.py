"""대화 번호표가 checkpoint 를 오가도 같은 것이 같은 번호를 받아야 합니다."""

from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.chat_references import ChatReferences, KnowledgeHandle


def test_state_를_오가도_번호가_그대로다() -> None:
    first = ChatReferences()
    first.notes.label_of("note-a")
    first.items.label_of(KnowledgeHandle("proj", 4, ApprovedReference(Tsid(7), 2)))
    first.relations.label_of(Tsid(9))

    second = ChatReferences()
    second.merge_state(first.to_state())
    second.notes.label_of("note-b")

    assert (second.notes.label_of("note-a"), second.notes.label_of("note-b")) == ("N1", "N2")
    assert second.items.item_at("K1") == KnowledgeHandle("proj", 4, ApprovedReference(Tsid(7), 2))
    assert second.relations.item_at("R1") == Tsid(9)


def test_모양이_다른_state_는_건너뛴다() -> None:
    """옛 checkpoint 나 손상된 값으로 턴이 죽지 않습니다. 번호만 새로 시작합니다."""
    table = ChatReferences()

    table.merge_state({"notes": "not-a-list", "items": [{"id": "bad"}], "evidence": None})

    assert (len(table.notes), len(table.items), len(table.evidence)) == (0, 0, 0)
