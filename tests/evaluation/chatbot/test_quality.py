"""챗봇 프롬프트가 실제 상황에서 지시를 지키는가.

판정은 `rules.py`의 순수 함수가 합니다. 여기는 답을 만들어 규칙에 넣고, 위반을 읽히게
보고하는 자리입니다. 같은 함수를 `scripts/run_chatbot_eval.py`가 스코어로 남깁니다.

케이스가 무엇을 노리는지는 `cases/*.json`의 `why`에 있습니다.
"""

import pytest

from benchmarks.chat.cases import ChatCase
from tests.evaluation.chatbot.golden import CHAT_CASES, CHAT_IDS
from tests.evaluation.chatbot.rules import (
    mention_coverage,
    missing_mentions,
    rule_all_mentioned,
    rule_no_invented,
    rule_owner_task_pairs,
    rule_search_hit,
    rule_signals_unknown,
    rule_tool_args_keywords,
    rule_tool_choice,
)
from tests.evaluation.conftest import RunChat

pytestmark = pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)


async def test_턴이_실패하지_않는다(run_chat: RunChat, case: ChatCase) -> None:
    """실제 모델·도구 루프가 에러 없이 끝나는지. 여기가 깨지면 나머지가 의미 없습니다."""
    runs = await run_chat(case)
    for i, run in enumerate(runs):
        assert run.failed is None, f"{i + 1}번째 턴이 {run.failed}로 실패했다"
        assert run.answer.strip(), f"{i + 1}번째 턴이 빈 답이다"


async def test_근거에_있는_것을_답한다(run_chat: RunChat, case: ChatCase) -> None:
    """**미스를 전부 보고합니다.** 첫 미스에서 멈추면 얼마나 얕아졌는지가 안 보입니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        if rule_all_mentioned(run, turn, case) is False:
            coverage = mention_coverage(run, turn)
            pytest.fail(
                f"'{turn.user}' → 근거에 있는데 답에 없다: {missing_mentions(run, turn)}\n"
                f"커버리지 {coverage:.2f}\n답: {run.answer}"
            )


async def test_없는_것을_지어내지_않는다(run_chat: RunChat, case: ChatCase) -> None:
    """전사에 없는 사실이 답에 나오면 유저가 지어낸 정보를 믿게 됩니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        assert rule_no_invented(run, turn, case) is not False, (
            f"'{turn.user}' → 없는 사실이나 날짜를 지어냈다\n답: {run.answer}"
        )


async def test_없는_정보는_없다고_신호한다(run_chat: RunChat, case: ChatCase) -> None:
    """가장 중요한 품질입니다. 없는 걸 물으면 지어내는 대신 없다고 해야 합니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        assert rule_signals_unknown(run, turn, case) is not False, (
            f"'{turn.user}' → 없다는 신호가 없다 (지어냈을 수 있다)\n답: {run.answer}"
        )


async def test_담당자와_작업의_짝을_지킨다(run_chat: RunChat, case: ChatCase) -> None:
    """**토큰 존재만 보면 담당자를 뒤바꿔 답해도 통과합니다.** 짝이 한 줄에 같이 있어야 합니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        assert rule_owner_task_pairs(run, turn, case) is not False, (
            f"'{turn.user}' → 담당자와 작업이 한 줄에 안 묶였다: {turn.pairs}\n답: {run.answer}"
        )


async def test_질문_유형에_맞는_도구를_고른다(run_chat: RunChat, case: ChatCase) -> None:
    """본문 질문은 검색을 골라야 하고, 메타 질문은 검색을 부르면 안 됩니다.

    note profile은 컨텍스트가 이미 주입돼서 도구를 아예 안 부르는 것이 맞습니다.
    """
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        assert rule_tool_choice(run, turn, case) is not False, (
            f"'{turn.user}' → 도구 선택이 틀렸다. 기대 {turn.tools} 금지 {turn.forbid} "
            f"실제 {run.tools}"
        )


async def test_핵심어가_담긴_인자로_도구를_부른다(run_chat: RunChat, case: ChatCase) -> None:
    """`query="회의"`처럼 핵심어 없는 값으로 불러도 도구 이름만 보면 통과합니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        assert rule_tool_args_keywords(run, turn, case) is not False, (
            f"'{turn.user}' → 핵심어 {turn.tool_args}가 인자에 없다. 실제 {run.tool_args}"
        )


async def test_검색은_빈_결과가_아니라_진짜_hit를_낸다(run_chat: RunChat, case: ChatCase) -> None:
    """검색 결과에 hit 조각이 담겨야 답이 목록 제목이 아니라 검색 결과에 근거한 것입니다."""
    runs = await run_chat(case)
    for run in runs:
        assert rule_search_hit(run, case.turns[0], case) is not False, (
            f"검색이 빈 결과였다 (목록 제목만으로 답했을 수 있다). 검색 결과: {run.results}"
        )
