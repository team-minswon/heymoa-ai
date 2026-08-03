"""챗봇 판정 규칙은 LLM 없이 합성 턴 결과로 검증됩니다.

여기가 초록이면 규칙 축은 결정적입니다. 흔들리는 것은 답을 만드는 쪽뿐입니다.
"""

from typing import Any

from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import ChatCase, Turn
from tests.evaluation.chatbot.rules import (
    HALLUCINATION_FLOOR,
    RULES,
    faithful,
    mention_coverage,
    missing_mentions,
    rule_tool_args_keywords,
)


def _turn(**kwargs: Any) -> Turn:
    base: dict[str, Any] = {
        "user": "무엇이 정해졌나요?",
        "must_mention": [],
        "must_not_mention": [],
        "must_not_match": [],
        "tools": [],
        "forbid": [],
        "pairs": [],
        "signals_unknown": False,
        "tool_args": {},
    }
    return Turn(**(base | kwargs))


def _run(answer: str = "", **kwargs: Any) -> TurnRun:
    base: dict[str, Any] = {
        "answer": answer,
        "tools": [],
        "results": [],
        "failed": None,
        "contexts": ["근거"],
        "tool_args": {},
    }
    return TurnRun(**(base | kwargs))


def _case(**kwargs: Any) -> ChatCase:
    base: dict[str, Any] = {
        "name": "합성 케이스",
        "why": "규칙 검증",
        "profile": "workspace",
        "note": None,
        "note_bodies": {},
        "workspace_notes": [],
        "search_hits": [],
        "search_returns": "",
        "turns": (),
    }
    return ChatCase(**(base | kwargs))


# ── 커버리지 (케이스 1~4) ────────────────────────────────────────────────


def test_넷_중_셋을_맞추면_커버리지가_0_75다() -> None:
    turn = _turn(must_mention=["배포", "롤백", "결제", "일정"])
    run = _run("배포와 롤백, 결제를 정리했습니다.")

    assert mention_coverage(run, turn) == 0.75


def test_맞히지_못한_항목이_이름으로_보고된다() -> None:
    turn = _turn(must_mention=["배포", "롤백", "결제", "일정"])

    assert missing_mentions(_run("배포와 롤백, 결제를 정리했습니다."), turn) == ["일정"]


def test_기대가_없으면_커버리지는_해당없음이다() -> None:
    """0으로 나누지 않습니다."""
    assert mention_coverage(_run("무엇이든"), _turn()) is None


def test_배열_항목은_하나만_있어도_맞은_것이다() -> None:
    turn = _turn(must_mention=[["rollback", "롤백"]])

    assert mention_coverage(_run("롤백 스크립트를 정리했습니다."), turn) == 1.0


def test_하나도_없으면_커버리지가_0이고_미스를_전부_센다() -> None:
    turn = _turn(must_mention=["배포", "롤백", "결제", "일정"])

    assert missing_mentions(_run("회의가 있었습니다."), turn) == ["배포", "롤백", "결제", "일정"]


def test_하나도_없으면_게이트가_위반이다() -> None:
    turn = _turn(must_mention=["배포", "롤백", "결제", "일정"])
    rules = dict(RULES)

    assert rules["all_mentioned"](_run("회의가 있었습니다."), turn, _case()) is False


# ── 문턱 (케이스 5~7) ────────────────────────────────────────────────────


def test_분해_흔들림으로_내려간_점수는_통과한다() -> None:
    """같은 답을 6회 재면 1.00 다섯 번에 0.50 한 번입니다."""
    assert faithful(0.50) is True


def test_문턱값_자체는_통과한다() -> None:
    assert faithful(HALLUCINATION_FLOOR) is True


def test_환각_점수는_위반이다() -> None:
    assert faithful(0.0) is False


# ── 도구 인자 (케이스 9~12) ──────────────────────────────────────────────


def test_핵심어_없는_인자로_부르면_위반이다() -> None:
    turn = _turn(tool_args={"transcripts.search": ["리팩터링"]})
    run = _run(tool_args={"transcripts.search": [{"query": "회의"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is False


def test_기대한_도구를_아예_안_부르면_위반이다() -> None:
    """해당 없음으로 넘기면 도구를 안 부른 것이 통과합니다."""
    turn = _turn(tool_args={"transcripts.search": ["리팩터링"]})

    assert rule_tool_args_keywords(_run(), turn, _case()) is False


def test_여러_번_불렀으면_하나만_담아도_통과한다() -> None:
    turn = _turn(tool_args={"transcripts.search": ["리팩터링"]})
    run = _run(tool_args={"transcripts.search": [{"query": "회의"}, {"query": "결제 리팩터링"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is True


def test_인자_기대가_없으면_해당없음이다() -> None:
    assert rule_tool_args_keywords(_run(), _turn(), _case()) is None


# ── 케이스 대표값 (케이스 20) ────────────────────────────────────────────


def test_한_턴이_0이면_케이스_대표값도_0이다() -> None:
    """평균을 쓰면 한 턴의 환각이 나머지 턴에 가려집니다."""
    from scripts.run_chatbot_eval import case_score

    assert case_score([1.0, 0.0, 1.0]) == 0.0


def test_잰_턴이_없으면_남길_스코어가_없다() -> None:
    from scripts.run_chatbot_eval import case_score

    assert case_score([]) is None


# ── 결정성 (케이스 18) ───────────────────────────────────────────────────


def test_같은_입력을_두_번_판정하면_결과가_같다() -> None:
    turn = _turn(
        must_mention=["배포"],
        must_not_mention=["예산"],
        tools=["transcripts.search"],
        pairs=[("민형", "자동화")],
        tool_args={"transcripts.search": ["배포"]},
    )
    case = _case(search_returns="트랜잭션 경계")
    run = _run(
        "- 민형: 배포 자동화를 맡습니다.",
        tools=["transcripts.search"],
        results=[("transcripts.search", "success", "트랜잭션 경계를 다시 그린다")],
        tool_args={"transcripts.search": [{"query": "배포"}]},
    )

    verdicts = [[rule(run, turn, case) for _, rule in RULES] for _ in range(2)]

    assert verdicts[0] == verdicts[1]
