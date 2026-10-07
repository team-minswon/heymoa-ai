"""대화 번호표가 checkpoint 를 오가도 같은 것이 같은 번호를 받아야 합니다."""

import pytest

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.chat.chat_references import (
    ChatReferences,
    KnowledgeHandle,
    ProposalHandle,
)


def test_state_를_오가도_번호가_그대로다() -> None:
    first = ChatReferences()
    first.notes.label_of("note-a")
    first.items.label_of(KnowledgeHandle("proj", 4, ApprovedReferenceDto(Tsid(7), 2)))
    first.relations.label_of(Tsid(9))

    second = ChatReferences()
    second.merge_state(first.to_state())
    second.notes.label_of("note-b")

    assert (second.notes.label_of("note-a"), second.notes.label_of("note-b")) == ("N1", "N2")
    assert second.items.item_at("K1") == KnowledgeHandle(
        "proj", 4, ApprovedReferenceDto(Tsid(7), 2)
    )
    assert second.relations.item_at("R1") == Tsid(9)


def test_모양이_다른_state_는_건너뛴다() -> None:
    """옛 checkpoint 나 손상된 값으로 턴이 죽지 않습니다. 번호만 새로 시작합니다."""
    table = ChatReferences()

    table.merge_state({"notes": "not-a-list", "items": [{"id": "bad"}], "evidence": None})

    assert (len(table.notes), len(table.items), len(table.evidence)) == (0, 0, 0)


def test_손상된_표_하나는_다른_표와_Agent_턴을_끝내지_않는다() -> None:
    table = ChatReferences()

    table.merge_state(
        {
            "notes": ["note-a"],
            "projects": ["project-a"],
            "items": [
                {
                    "project_id": "project-a",
                    "approval_version": 4,
                    "id": "not-a-tsid",
                    "revision": 1,
                }
            ],
            "relations": ["0HZX2K7M9Q4AF", "not-a-tsid"],
            "evidence": ["0HZX2K7M9Q4AG"],
        }
    )

    assert list(table.notes) == ["note-a"]
    assert list(table.projects) == ["project-a"]
    assert list(table.items) == []
    assert list(table.relations) == [parse_tsid("0HZX2K7M9Q4AF")]
    assert list(table.evidence) == [parse_tsid("0HZX2K7M9Q4AG")]


def test_손상_뒤_항목을_앞번호로_당겨_다른_대상에_연결하지_않는다() -> None:
    table = ChatReferences()

    table.merge_state(
        {
            "relations": ["0HZX2K7M9Q4AF", "broken", "0HZX2K7M9Q4AG"],
            "evidence": [],
        }
    )

    assert table.relations.item_at("R1") == parse_tsid("0HZX2K7M9Q4AF")
    assert table.relations.item_at("R2") is None


def test_bool_버전과_중복_checkpoint는_번호를_재배치하지_않는다() -> None:
    handle = {
        "project_id": "project-a",
        "approval_version": 4,
        "id": "0HZX2K7M9Q4AF",
        "revision": 1,
    }
    table = ChatReferences()

    table.merge_state({"items": [handle, {**handle, "approval_version": True}, handle]})

    assert len(table.items) == 1


def test_이미_복구한_접두_뒤의_새_checkpoint_항목을_이어_붙인다() -> None:
    table = ChatReferences()
    table.merge_state({"notes": ["note-a"]})

    table.merge_state({"notes": ["note-a", "note-b"]})

    assert list(table.notes) == ["note-a", "note-b"]


def test_실린_번호를_가리키는_표식은_풀린다() -> None:
    table = ChatReferences()
    table.projects.label_of("proj")

    assert table.resolves("P1")


def test_없는_번호를_가리키는_표식은_안_풀린다() -> None:
    table = ChatReferences()
    table.notes.label_of("note-a")

    assert not table.resolves("N2")


def test_다른_표의_번호로는_안_풀린다() -> None:
    """`K1` 이 회의록 N1 을 가리키면 지어낸 번호가 조용히 통과합니다."""
    table = ChatReferences()
    table.notes.label_of("note-a")

    assert not table.resolves("K1")


def test_명제_번호는_state_를_오가도_같은_명제를_가리킨다() -> None:
    """이력에 남은 `proposal_open(item="D1")` 이 다음 턴에도 같은 명제를 엽니다."""
    first = ChatReferences()
    first.proposals.label_of(ProposalHandle("note-a", "0K9GVJT2C4Q2A"))

    second = ChatReferences()
    second.merge_state(first.to_state())

    assert second.proposals.item_at("D1") == ProposalHandle("note-a", "0K9GVJT2C4Q2A")


def test_명제_번호를_가리키는_표식은_풀린다() -> None:
    table = ChatReferences()
    table.proposals.label_of(ProposalHandle("note-a", "0K9GVJT2C4Q2A"))

    assert table.resolves("D1")


def test_명제_번호는_다른_표의_글자와_겹치지_않는다() -> None:
    table = ChatReferences()

    labels = {
        table.notes.label_of("n")[:1],
        table.projects.label_of("p")[:1],
        table.items.label_of(KnowledgeHandle("p", 1, ApprovedReferenceDto(Tsid(1), 1)))[:1],
        table.relations.label_of(Tsid(2))[:1],
        table.evidence.label_of(Tsid(3))[:1],
        table.proposals.label_of(ProposalHandle("n", "x"))[:1],
    }

    assert len(labels) == 6


def test_번호의_화면_이름이_다음_턴에도_남는다() -> None:
    """다음 턴의 답이 지난 턴의 번호를 쓰면 같은 이름으로 바꿔야 합니다."""
    before = ChatReferences()
    before.named(before.notes.label_of("0NOTE1"), "출시 회의")
    after = ChatReferences()

    after.merge_state(before.to_state())

    assert after.screen_name("N1") == "출시 회의"


def test_이름을_모르는_번호는_종류_이름으로_부른다() -> None:
    references = ChatReferences()
    references.items.add_item("item")  # type: ignore[arg-type]

    assert references.screen_name("K1") == "항목"


def test_문자열이_아닌_이름은_복원하지_않는다() -> None:
    """손상된 이름이 「3」 같은 글자로 화면에 나가면 안 됩니다. 종류 이름으로 물러섭니다."""
    references = ChatReferences()

    references.merge_state({"notes": ["0NOTE1"], "names": {"N1": 3}})

    assert references.screen_name("N1") == "회의"


def test_이름_칸이_사전이_아니어도_번호표는_복원한다() -> None:
    """이름 칸 하나가 망가졌다고 턴이 죽거나 번호를 잃지 않습니다."""
    references = ChatReferences()

    references.merge_state({"notes": ["0NOTE1"], "names": ["N1"]})

    assert references.resolves("N1")


@pytest.mark.xfail(
    reason="번호표는 손상 지점에서 복원을 멈추지만 이름 칸은 통째로 복원해, 비워진 번호의 옛 이름이 "
    "그 번호를 새로 받은 회의에 붙습니다",
    strict=True,
)
def test_복원이_멈춘_번호의_옛_이름은_새로_받은_회의에_붙지_않는다() -> None:
    references = ChatReferences()
    references.merge_state(
        {"notes": ["0NOTE1", 7], "names": {"N1": "출시 회의", "N2": "지난주 회고"}}
    )

    references.notes.label_of("0NOTE9")

    assert references.screen_name("N2") == "회의"
