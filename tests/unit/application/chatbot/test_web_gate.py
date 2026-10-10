"""웹 검색의 문: 여는 까닭 둘, 턴당 상한, 검색어 검사."""

import pytest

from heymoa.application.policies.chat import WebSearchSpec
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.application.services.chat.web_gate import WebReason, WebRefusal, check_web_search
from tests.factories.policies import WEB_SEARCH

SPEC = WebSearchSpec.model_validate(WEB_SEARCH)


def _check(
    query: str = "LangGraph 최신 버전",
    reason: str = WebReason.USER_REQUEST,
    *,
    unfound: tuple[str, ...] = (),
    sent: int = 0,
    references: ChatReferences | None = None,
    participants: tuple[str, ...] = (),
) -> WebRefusal | None:
    return check_web_search(
        query,
        reason,
        spec=SPEC,
        unfound=unfound,
        sent=sent,
        references=references or ChatReferences(),
        participants=participants,
    )


def test_사용자_요청은_탐색_없이_열린다() -> None:
    assert _check() is None


def test_회의에_없음은_더_찾을_곳_없는_못_찾은_질문이_있어야_열린다() -> None:
    assert _check(reason=WebReason.NOT_IN_MEETINGS, unfound=("다음 버전",)) is None


def test_회의에_없음인데_탐색_보고가_없으면_닫힌다() -> None:
    assert _check(reason=WebReason.NOT_IN_MEETINGS) is WebRefusal.CLOSED


def test_모르는_까닭은_닫힌다() -> None:
    assert _check(reason="curious", unfound=("다음 버전",)) is WebRefusal.CLOSED


def test_턴당_상한에_닿으면_막힌다() -> None:
    assert _check(sent=SPEC.searches_per_turn) is WebRefusal.LIMIT


def test_길이_상한을_넘는_검색어는_막힌다() -> None:
    assert _check("가" * (SPEC.query_chars + 1)) is WebRefusal.TOO_LONG


def test_번호표의_내부_번호가_든_검색어는_막힌다() -> None:
    references = ChatReferences()
    references.notes.add_item("0NOTEA0000001")

    assert _check("N1 회의의 LangGraph", references=references) is WebRefusal.REFERENCE


def test_번호표에_없는_같은_꼴의_낱말은_막지_않는다() -> None:
    assert _check("AWS E2 인스턴스 가격") is None


def test_참여자_이름이_든_검색어는_막힌다() -> None:
    assert _check("서연 LangGraph 발표", participants=("서연",)) is WebRefusal.PARTICIPANT


@pytest.mark.parametrize("query", ["서 연 LangGraph", "서\u200b연 LangGraph", "Kim Seoyeon 발표"])
def test_띄어_쓰거나_보이지_않는_글자를_넣은_이름도_막힌다(query: str) -> None:
    assert _check(query, participants=("서연", "kim seoyeon")) is WebRefusal.PARTICIPANT


@pytest.mark.parametrize("query", ["n1 회의의 LangGraph", "Ｎ１ 회의의 LangGraph"])
def test_소문자나_전각으로_쓴_내부_번호도_막힌다(query: str) -> None:
    references = ChatReferences()
    references.notes.add_item("0NOTEA0000001")

    assert _check(query, references=references) is WebRefusal.REFERENCE
