"""번호를 매기는 것과 되돌리는 것이 한 표에 있어야 렌더와 해석이 어긋나지 않습니다."""

import pytest

from heymoa.application.identifiers.ordinals import OrdinalTable


def test_넣은_순서가_1부터의_번호다() -> None:
    assert list(OrdinalTable(("a", "b")).numbered_items()) == [(1, "a"), (2, "b")]


def test_같은_것을_다시_넣으면_처음_번호다() -> None:
    table = OrdinalTable(("a",))

    assert (table.add_item("a"), len(table)) == (1, 1)


def test_번호로_되돌린다() -> None:
    assert OrdinalTable(("a", "b")).item_at(2) == "b"


@pytest.mark.parametrize("value", [0, 3, -1, True, "x", None, 2.0])
def test_없는_번호는_None_이다(value: object) -> None:
    assert OrdinalTable(("a", "b")).item_at(value) is None


def test_접두사가_표기에_붙고_되돌릴_때_벗겨진다() -> None:
    table: OrdinalTable[str] = OrdinalTable(prefix="N")

    assert (
        table.label_of("note-1"),
        table.item_at("N1"),
        table.item_at("[n1]"),
        table.item_at(1),
    ) == (
        "N1",
        "note-1",
        "note-1",
        "note-1",
    )


def test_남의_접두사는_안_받는다() -> None:
    """`K3` 을 회의록 표에 넣으면 회의록 3 이 아니라 모델의 실수입니다."""
    assert OrdinalTable(("a", "b", "c"), prefix="N").item_at("K3") is None


def test_등록된_항목과_같은_원본_TSID도_번호_대신_받지_않는다() -> None:
    raw = "0HZX2K7M9Q4AF"

    assert OrdinalTable((raw,), prefix="N").item_at(raw) is None


def test_require_는_없으면_무엇의_번호인지_말하며_올린다() -> None:
    with pytest.raises(ValueError, match="명제 번호가 모델 입력에 없습니다"):
        OrdinalTable(("a",)).require_item(2, "명제")


def test_number_of_는_렌더에_안_보인_것을_거절한다() -> None:
    with pytest.raises(KeyError):
        OrdinalTable(("a",)).number_of("b")
