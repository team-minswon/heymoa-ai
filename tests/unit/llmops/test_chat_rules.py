"""챗봇 판정 규칙은 LLM 없이 합성 턴 결과로 검증됩니다.

여기가 초록이면 규칙 축은 결정적입니다. 흔들리는 것은 답을 만드는 쪽뿐입니다.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import CASE_DIR, ChatCase, Turn
from tests.evaluation.chatbot.rules import (
    HALLUCINATION_FLOOR,
    RULES,
    faithful,
    mention_coverage,
    missing_mentions,
    rule_preamble_first,
    rule_reasoning_budget,
    rule_search_hit,
    rule_tool_args_keywords,
    rule_tool_choice,
    rule_tools_finished,
)

_CASE_PATHS = sorted(CASE_DIR.glob("*.json"))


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
        "first_text_at": None,
        "tool_starts": {},
        "approval_pending": None,
        "metrics": None,
    }
    return TurnRun(**(base | kwargs))


def _case(**kwargs: Any) -> ChatCase:
    base: dict[str, Any] = {
        "name": "합성 케이스",
        "why": "규칙 검증",
        "profile": "workspace",
        "kind": "personal",
        "integrations": (),
        "external": (),
        "approves": False,
        "reasoning_ceiling": 0,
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


def test_인자_이름과_같은_핵심어는_값에서_찾는다() -> None:
    """이름까지 보면 `query`를 핵심어로 적은 케이스가 무엇을 넣고 불러도 통과합니다."""
    turn = _turn(tool_args={"transcripts.search": ["query"]})
    run = _run(tool_args={"transcripts.search": [{"query": "회의"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is False


def test_여러_번_불렀으면_하나만_담아도_통과한다() -> None:
    turn = _turn(tool_args={"transcripts.search": ["리팩터링"]})
    run = _run(tool_args={"transcripts.search": [{"query": "회의"}, {"query": "결제 리팩터링"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is True


def test_핵심어를_하나만_담은_호출은_위반이다() -> None:
    """한 호출이 기대한 핵심어를 **전부** 담아야 합니다. 하나만 걸려도 통과하면
    `query="결제"`처럼 절반짜리 질의가 통과합니다."""
    turn = _turn(tool_args={"transcripts.search": ["결제", "리팩터링"]})
    run = _run(tool_args={"transcripts.search": [{"query": "결제 회의"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is False


def test_핵심어가_여러_호출에_흩어져_있으면_위반이다() -> None:
    """호출 둘을 합쳐서 세면 도구를 두 번 부르는 것만으로 기대가 채워집니다."""
    turn = _turn(tool_args={"transcripts.search": ["결제", "리팩터링"]})
    run = _run(tool_args={"transcripts.search": [{"query": "결제"}, {"query": "리팩터링"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is False


def test_기대한_도구_중_하나만_불러도_위반이다() -> None:
    """도구별로 전부 봐야 합니다. 첫 도구에서 멈추면 나머지 기대가 안 재집니다."""
    turn = _turn(tool_args={"transcripts.search": ["결제"], "notes.read": ["0NOTE"]})
    run = _run(tool_args={"transcripts.search": [{"query": "결제"}]})

    assert rule_tool_args_keywords(run, turn, _case()) is False


def test_인자_기대가_없으면_해당없음이다() -> None:
    assert rule_tool_args_keywords(_run(), _turn(), _case()) is None


# ── note profile 의 기본값 ───────────────────────────────────────────────


def test_note는_아무_기대가_없으면_도구를_안_부르는_것이_맞다() -> None:
    assert rule_tool_choice(_run("바로 답합니다."), _turn(), _case(profile="note")) is True


def test_note_케이스가_적은_금지_기대가_무시되지_않는다() -> None:
    """정책을 앞에 두면 케이스가 적은 것이 조용히 안 재집니다."""
    turn = _turn(forbid=["transcripts.search"])
    run = _run("검색했습니다.", tools=["transcripts.search"])

    assert rule_tool_choice(run, turn, _case(profile="note")) is False


def test_note_케이스가_도구를_요구하면_통과할_수_있다() -> None:
    """정책과 기대가 부딪히면 통과 불가능한 케이스가 됩니다."""
    turn = _turn(tools=["transcripts.search"])
    run = _run("검색했습니다.", tools=["transcripts.search"])

    assert rule_tool_choice(run, turn, _case(profile="note")) is True


# ── 검색을 안 부른 턴은 누가 잡나 ────────────────────────────────────────
#
# `search_hit`은 "검색이 hit를 냈나"만 봅니다. "검색을 불렀어야 하나"는 케이스가 턴마다
# 적는 기대(`tools`)의 몫이고 `tool_choice`가 집니다. 두 규칙의 책임이 갈리는 자리라
# 한쪽을 고칠 때 다른 쪽이 비지 않는지 여기서 봅니다.


def test_검색을_안_부른_턴은_search_hit이_해당없음이다() -> None:
    turn = _turn(tools=["transcripts.search"])
    case = _case(search_returns="트랜잭션 경계")

    assert rule_search_hit(_run("목록입니다."), turn, case) is None


def test_검색을_안_부른_것은_도구_선택_규칙이_잡는다() -> None:
    """`search_hit`이 넘긴 것을 여기가 받습니다. 둘 다 비면 안 부른 것이 통과합니다."""
    turn = _turn(tools=["transcripts.search"])

    assert rule_tool_choice(_run("목록입니다."), turn, _case()) is False


def test_검색이_빈_결과였으면_위반이다() -> None:
    """주입된 목록 제목만으로 답한 것을 가릅니다."""
    case = _case(search_returns="트랜잭션 경계")
    run = _run(tools=["transcripts.search"], results=[("transcripts.search", "success", "0건")])

    assert rule_search_hit(run, _turn(), case) is False


# ── 프리앰블 (케이스 12~14) ─────────────────────────────────────────────


def test_도구를_부르기_전에_알렸으면_통과다() -> None:
    run = _run("먼저 찾아볼게요.", first_text_at=1, tool_starts={"transcripts.search": 3})

    assert rule_preamble_first(run, _turn(), _case()) is True


def test_도구_뒤에야_말했으면_위반이다() -> None:
    """프리앰블 지시를 지우면 첫 텍스트가 도구 뒤 최종 답으로 밀립니다."""
    run = _run("찾아보니 이렇습니다.", first_text_at=6, tool_starts={"transcripts.search": 3})

    assert rule_preamble_first(run, _turn(), _case()) is False


def test_텍스트를_한_줄도_안_내고_도구를_불렀으면_위반이다() -> None:
    run = _run(tools=["transcripts.search"], tool_starts={"transcripts.search": 3})

    assert rule_preamble_first(run, _turn(), _case()) is False


def test_도구를_안_부른_턴은_해당없음이다() -> None:
    assert rule_preamble_first(_run("바로 답합니다.", first_text_at=1), _turn(), _case()) is None


def test_provider_안에서만_부른_도구는_해당없음이다() -> None:
    """provider 텍스트는 도구 확정 시점에 같이 흘러서 순서 비교가 공허합니다."""
    run = _run("이슈를 찾아볼게요.", first_text_at=4, tool_starts={"linear.search_issues": 2})

    assert rule_preamble_first(run, _turn(), _case()) is None


# ── 도구가 끝까지 돌았나 ────────────────────────────────────────────────


def test_승인_대기로_남은_턴은_도구를_돈_것이_아니다() -> None:
    """시작만 보면 승인 앞에서 멈춘 호출도 "불렀다"로 통과합니다."""
    turn = _turn(tools=["linear.create_issue"])
    run = _run(tools=["linear.create_issue"], approval_pending="linear.create_issue")

    assert rule_tools_finished(run, turn, _case()) is False


def test_도구가_성공으로_끝났으면_통과다() -> None:
    turn = _turn(tools=["linear.search_issues"])
    run = _run(results=[("linear.search_issues", "success", "이슈 2건")])

    assert rule_tools_finished(run, turn, _case()) is True


def test_도구가_실패로_끝났으면_위반이다() -> None:
    """대역이 모르는 요청을 받으면 여기로 떨어집니다."""
    turn = _turn(tools=["linear.search_issues"])
    run = _run(results=[("linear.search_issues", "error", "외부 도구 호출에 실패했습니다")])

    assert rule_tools_finished(run, turn, _case()) is False


def test_기대한_도구가_없으면_해당없음이다() -> None:
    assert rule_tools_finished(_run(), _turn(), _case()) is None


# ── 추론 토큰 상한 ──────────────────────────────────────────────────────


def test_상한을_넘은_추론_토큰은_위반이다() -> None:
    """provider 강도를 올리면 이 값이 오릅니다. 절대 시간과 달리 회선에 안 흔들립니다."""
    run = _run(metrics={"first_token_ms": "1200", "reasoning_tokens": "900"})

    assert rule_reasoning_budget(run, _turn(), _case(reasoning_ceiling=600)) is False


def test_상한_안이면_통과다() -> None:
    run = _run(metrics={"first_token_ms": "1200", "reasoning_tokens": "384"})

    assert rule_reasoning_budget(run, _turn(), _case(reasoning_ceiling=600)) is True


def test_지표_줄이_안_온_턴은_통과로_위조하지_않는다() -> None:
    assert rule_reasoning_budget(_run(), _turn(), _case(reasoning_ceiling=600)) is None


def test_상한을_안_적은_케이스는_해당없음이다() -> None:
    run = _run(metrics={"first_token_ms": "1200", "reasoning_tokens": "900"})

    assert rule_reasoning_budget(run, _turn(), _case()) is None


# ── 케이스 대표값 (케이스 20) ────────────────────────────────────────────


def test_한_턴이_0이면_케이스_대표값도_0이다() -> None:
    """평균을 쓰면 한 턴의 환각이 나머지 턴에 가려집니다."""
    from scripts.run_chatbot_eval import case_score

    assert case_score([1.0, 0.0, 1.0]) == 0.0


def test_잰_턴이_없으면_남길_스코어가_없다() -> None:
    from scripts.run_chatbot_eval import case_score

    assert case_score([]) is None


_TWO_TURN_CASE: dict[str, Any] = {
    "name": "합성 케이스",
    "why": "규칙 검증",
    "profile": "workspace",
    "turns": [
        {"user": "무엇이 정해졌나요?", "expect": {"must_mention": ["배포", "롤백"]}},
        {"user": "결제는요?", "expect": {"must_mention": ["결제"]}},
    ],
}


def test_한_턴만_어겨도_케이스_스코어가_0으로_내려간다() -> None:
    """`case_score`가 아니라 평가자가 실제로 내보내는 값을 봅니다.

    평균으로 바꾸면 여기가 0.5가 되어 빨개집니다.
    """
    from scripts.run_chatbot_eval import _evaluator

    output = [asdict(_run("배포와 롤백입니다.")), asdict(_run("모르겠습니다."))]

    found = {e.name: e.value for e in _evaluator()(output=output, input=_TWO_TURN_CASE)}

    assert found["mention_coverage"] == 0.0


def test_케이스_스코어_코멘트에_턴별_값이_남는다() -> None:
    """대표값만 남기면 어느 턴이 떨어뜨렸는지가 회차 비교에서 안 보입니다."""
    from scripts.run_chatbot_eval import _evaluator

    output = [asdict(_run("배포와 롤백입니다.")), asdict(_run("모르겠습니다."))]

    found = {e.name: e.comment for e in _evaluator()(output=output, input=_TWO_TURN_CASE)}

    assert found["mention_coverage"] == "턴별 [1.0, 0.0]"


def test_턴을_덜_채점했으면_아무_스코어도_안_남긴다() -> None:
    """대표값이 최솟값이라 빠진 턴이 있으면 어긴 턴이 빠진 채 만점으로 보고됩니다."""
    from scripts.run_chatbot_eval import _turn_scores

    assert _turn_scores([asdict(_run("배포와 롤백입니다."))], _TWO_TURN_CASE) == {}


def test_케이스가_실패해_빈_결과가_오면_스코어를_안_만든다() -> None:
    """`run_case`가 터진 아이템은 빈 출력으로 남습니다. 0점으로 세면 회차 평균이 왜곡됩니다."""
    from scripts.run_chatbot_eval import _evaluator

    assert _evaluator()(output=[], input=_TWO_TURN_CASE) == []


def test_출력_모양이_어긋난_아이템이_회차를_멈추지_않는다() -> None:
    """채점이 터지면 그 아이템만 스코어 없이 넘어가야 합니다. 새면 회차가 멈춥니다."""
    from scripts.run_chatbot_eval import _evaluator

    output = [{"없는필드": 1}, {"없는필드": 2}]

    assert _evaluator()(output=output, input=_TWO_TURN_CASE) == []


@pytest.mark.parametrize("path", _CASE_PATHS, ids=[p.stem for p in _CASE_PATHS])
def test_실제_케이스마다_잴_수_있는_스코어가_하나는_있다(path: Path) -> None:
    """전 규칙이 해당 없음이면 회차에 스코어가 한 줄도 안 남습니다.

    빨간불이 아니라 **무음**이라 Langfuse에서는 회귀가 아니라 데이터 없음으로 보입니다.
    등록된 아이템의 기대값이 조용히 비면 여기가 먼저 빨개집니다.
    """
    from scripts.run_chatbot_eval import _turn_scores

    raw = json.loads(path.read_text(encoding="utf-8"))
    output = [asdict(_run()) for _ in raw["turns"]]

    assert _turn_scores(output, raw)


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
