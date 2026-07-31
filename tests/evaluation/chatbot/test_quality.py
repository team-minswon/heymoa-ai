"""챗봇 프롬프트가 실제 상황에서 지시를 지키는가.

규칙으로 잡히는 것만 봅니다.
- **근거 준수**: 전사에 있는 것만 답하고(`must_mention`) 없는 것을 지어내지 않는다(`must_not_mention`).
- **거절**: 없는 정보를 물으면 날짜·사실을 만들지 말고 없다고 신호한다(`signals_unknown`).
- **도구 선택**: 메타 질문은 목록을, 본문 질문은 검색을 고른다(`tools`).
- **멀티턴**: 대명사를 앞 턴으로 푼다.

케이스가 무엇을 노리는지는 `chat_data/*.json`의 `why`에 있습니다.
"""

import re
from collections.abc import Awaitable, Callable

import pytest

from tests.evaluation.chatbot.loading import CHAT_CASES, CHAT_IDS, ChatCase
from tests.evaluation.conftest import _TurnRun

RunChat = Callable[[ChatCase], Awaitable[list[_TurnRun]]]

pytestmark = pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)

# 답이 "모른다/없다"를 신호하는 표현들. 하나라도 있으면 거절로 봅니다.
UNKNOWN_SIGNALS = (
    "없습니다",
    "없어요",
    "않았습니다",
    "않습니다",
    "언급되지",
    "나오지 않",
    "확인되지",
    "찾을 수 없",
    "알 수 없",
    "정해지지",
    "기록되어 있지",
    "포함되어 있지",
    "언급이 없",
)


def _mentions(text: str, expected: str | list[str]) -> bool:
    """리스트면 그중 하나만 있어도 됩니다. 표기 차이(rollback/롤백)를 흡수합니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(word.lower() in text.lower() for word in candidates)


async def test_턴이_실패하지_않는다(run_chat: RunChat, case: ChatCase) -> None:
    """실제 모델·도구 루프가 에러 없이 끝나는지. 여기가 깨지면 나머지가 의미 없습니다."""
    runs = await run_chat(case)
    for i, run in enumerate(runs):
        assert run.failed is None, f"{i + 1}번째 턴이 {run.failed}로 실패했다"
        assert run.answer.strip(), f"{i + 1}번째 턴이 빈 답이다"


async def test_근거에_있는_것을_답한다(run_chat: RunChat, case: ChatCase) -> None:
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        for expected in turn.must_mention:
            assert _mentions(run.answer, expected), (
                f"'{turn.user}' → 근거에 있는데 답에 없다: {expected}\n답: {run.answer}"
            )


async def test_없는_것을_지어내지_않는다(run_chat: RunChat, case: ChatCase) -> None:
    """전사에 없는 사실이 답에 나오면 유저가 지어낸 정보를 믿게 됩니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        for banned in turn.must_not_mention:
            assert banned not in run.answer, f"'{turn.user}' → 지어냈다: {banned}\n답: {run.answer}"
        for pattern in turn.must_not_match:
            # 숫자 날짜·시각은 문자열 목록으로 못 막습니다. "7월 30일 13시"처럼 지어내면 여기서 잡힙니다.
            found = re.search(pattern, run.answer)
            assert not found, (
                f"'{turn.user}' → 날짜·시각을 지어냈다: {found.group() if found else pattern}\n답: {run.answer}"
            )


async def test_없는_정보는_없다고_신호한다(run_chat: RunChat, case: ChatCase) -> None:
    """가장 중요한 품질입니다. 없는 걸 물으면 지어내는 대신 없다고 해야 합니다."""
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        if not turn.signals_unknown:
            continue
        assert any(sig in run.answer for sig in UNKNOWN_SIGNALS), (
            f"'{turn.user}' → 없다는 신호가 없다 (지어냈을 수 있다)\n답: {run.answer}"
        )


async def test_담당자와_작업의_짝을_지킨다(run_chat: RunChat, case: ChatCase) -> None:
    """**토큰 존재만 보면 담당자를 뒤바꿔 답해도 통과합니다.** 짝이 한 줄에 같이 있어야 합니다.

    액션아이템은 줄마다 하나씩이라, "민형=자동화"가 뒤바뀌면 그 줄에서 짝이 깨집니다.
    """
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        lines = [ln.lower() for ln in run.answer.splitlines() if ln.strip()]
        for owner, task in turn.pairs:
            assert any(owner.lower() in ln and _mentions(ln, task) for ln in lines), (
                f"'{turn.user}' → 담당자와 작업이 한 줄에 안 묶였다: {owner} ↔ {task}\n답: {run.answer}"
            )


async def test_질문_유형에_맞는_도구를_고른다(run_chat: RunChat, case: ChatCase) -> None:
    """본문 질문은 검색을 골라야 한다. note profile은 도구를 아예 안 부른다.

    **메타 질문(`notes.list`)은 기대에 안 넣는다** — workspace profile의 `NoteIndex`가
    노트 목록을 이미 시스템 프롬프트에 주입해서, 모델이 도구를 다시 부르지 않고 그 컨텍스트로
    답하는 게 맞다. 검색 결과는 주입되지 않으니 본문 질문만 도구가 강제된다.
    """
    runs = await run_chat(case)
    for turn, run in zip(case.turns, runs, strict=True):
        if case.profile == "note":
            assert run.tools == [], (
                f"'{turn.user}' → note profile은 즉답인데 도구를 불렀다: {run.tools}"
            )
        for tool in turn.tools:
            assert tool in run.tools, (
                f"'{turn.user}' → {tool}를 골랐어야 한다. 실제로 부른 도구: {run.tools}"
            )
        # **금지 도구 검사.** `tools: []`만으로는 workspace에서 아무 도구나 불러도 통과합니다.
        # 메타 질문이 검색을 부르는 건 잘못된 선택입니다 — 여기서 막습니다.
        for banned in turn.forbid:
            assert banned not in run.tools, (
                f"'{turn.user}' → {banned}는 부르지 말았어야 한다. 부른 도구: {run.tools}"
            )


async def test_검색은_빈_결과가_아니라_진짜_hit를_낸다(run_chat: RunChat, case: ChatCase) -> None:
    """**모델이 주입된 목록 제목만으로 답하고 검색이 빈 결과였을 수 있습니다.**

    검색 도구 결과에 hit 조각(`search_returns`)이 담겨야 — 검색이 실제로 그 노트를 찾았고,
    답이 목록이 아니라 검색 결과에 근거한 것입니다.
    """
    if not case.search_returns:
        pytest.skip("검색 결과를 검증할 케이스가 아니다")
    runs = await run_chat(case)
    for run in runs:
        search = [summary for name, _status, summary in run.results if name == "transcripts.search"]
        if not search:
            continue
        assert any(case.search_returns in summary for summary in search), (
            f"검색이 빈 결과였다 (목록 제목만으로 답했을 수 있다). 검색 결과: {search}"
        )
