"""그림자 관문이 답의 줄과 표식을 어떻게 세나. 막지는 않고 세기만 합니다."""

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.application.services.chat.citation_check import CitationCheck, check_citations


def _references() -> ChatReferences:
    table = ChatReferences()
    table.notes.label_of("note-a")
    return table


def test_줄과_표식_없는_줄과_없는_번호를_센다() -> None:
    check = check_citations((("N1",), (), ("N99",)), _references())

    assert check == CitationCheck(claims=3, uncited=1, unknown_labels=("N99",))


def test_줄이_없으면_셋_다_0이다() -> None:
    """답이 비었거나 표식만 있던 턴입니다. 비율의 분모에서 빠져야 합니다."""
    assert check_citations((), _references()) == CitationCheck(
        claims=0, uncited=0, unknown_labels=()
    )


def test_한_줄의_없는_번호는_표식마다_센다() -> None:
    check = check_citations((("N7", "K3"),), _references())

    assert check.unknown == 2


def test_없는_번호가_있으면_고쳐_쓸_실패다() -> None:
    assert CitationCheck(claims=2, uncited=0, unknown_labels=("N9",)).is_failing(None)


def test_문턱이_없으면_표식_없는_줄만으로는_실패가_아니다() -> None:
    assert not CitationCheck(claims=2, uncited=2, unknown_labels=()).is_failing(None)


def test_표식_없는_줄의_비율이_문턱에_닿으면_실패다() -> None:
    assert CitationCheck(claims=4, uncited=2, unknown_labels=()).is_failing(0.5)


def test_표식_없는_줄의_비율이_문턱_아래면_실패가_아니다() -> None:
    assert not CitationCheck(claims=4, uncited=1, unknown_labels=()).is_failing(0.5)


def test_줄이_없으면_문턱이_있어도_실패가_아니다() -> None:
    """비율의 분모가 없습니다. 표식만 있던 답을 고쳐 쓰게 하지 않습니다."""
    assert not CitationCheck(claims=0, uncited=0, unknown_labels=()).is_failing(0.5)
