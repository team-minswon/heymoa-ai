"""검색 카드 요약의 건수로 빈 결과를 가립니다. 조회 도구 카드에는 본문이 안 실립니다."""

from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import ChatCase, build_case
from tests.evaluation.chatbot.rules import rule_search_hit

_HIT = {"noteId": "0NOTEA0000001", "text": "결제 얘기", "startMs": 0}


def _case(search_hits: list[dict[str, object]]) -> ChatCase:
    return build_case(
        {
            "name": "검색",
            "why": "규칙 검사",
            "profile": "workspace",
            "search_hits": search_hits,
            "turns": [{"user": "결제 얘기 언제 나왔어?", "expect": {}}],
        }
    )


def _run(summary: str) -> TurnRun:
    return TurnRun(
        answer="답",
        tools=["transcripts.search"],
        results=[("transcripts.search", "success", summary)],
        failed=None,
        contexts=[],
    )


def test_건수가_있으면_진짜_hit다() -> None:
    assert rule_search_hit(_run('전사 검색 · "결제" · 2건'), _case([_HIT]).turns[0], _case([_HIT]))


def test_0건이면_빈_결과다() -> None:
    case = _case([_HIT])

    assert rule_search_hit(_run('전사 검색 · "결제" · 0건'), case.turns[0], case) is False


def test_hit를_안_심은_케이스는_해당_없음이다() -> None:
    case = _case([])

    assert rule_search_hit(_run('전사 검색 · "결제" · 0건'), case.turns[0], case) is None
