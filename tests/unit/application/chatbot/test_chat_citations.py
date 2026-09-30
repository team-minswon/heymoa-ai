"""그림자 관문이 답의 줄과 표식을 어떻게 세나. 막지는 않고 세기만 합니다."""

from heymoa.application.services.chat_citations import CitationCheck, check_citations
from heymoa.application.services.chat_references import ChatReferences


def _references() -> ChatReferences:
    table = ChatReferences()
    table.notes.label_of("note-a")
    return table


def test_줄과_표식_없는_줄과_없는_번호를_센다() -> None:
    check = check_citations((("N1",), (), ("N99",)), _references())

    assert check == CitationCheck(claims=3, uncited=1, unknown=1)


def test_줄이_없으면_셋_다_0이다() -> None:
    """답이 비었거나 표식만 있던 턴입니다. 비율의 분모에서 빠져야 합니다."""
    assert check_citations((), _references()) == CitationCheck(claims=0, uncited=0, unknown=0)


def test_한_줄의_없는_번호는_표식마다_센다() -> None:
    check = check_citations((("N7", "K3"),), _references())

    assert check.unknown == 2
