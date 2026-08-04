"""faithfulness 실패 메시지가 다음 회차의 재료를 담는지 봅니다.

게이트 본체는 eval(과금)이지만, 실패했을 때 무엇을 남기는가는 판정자를 대역으로 세우면
LLM 없이 재집니다. 심판이 0점을 준 상황을 만들어 실제 assert를 터뜨리고 메시지를 봅니다.
"""

from typing import Any

import pytest

from tests.evaluation.chatbot import test_generation_quality as gate_module
from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import CHAT_CASES, ChatCase, Turn

SCORED_NOT_GATED = gate_module.SCORED_NOT_GATED
# 이름을 갈아 씁니다. `test_`로 시작하는 이름을 이 파일에 두면 다시 수집되어,
# 과금되는 게이트가 unit 마커를 달고 fixture 없이 돕니다.
faithfulness_gate = gate_module.test_답이_근거에_충실하다

_CONTEXT = "근거-스냅숏: 지원이 롤백 스크립트를 금요일까지 정리하기로 했습니다"
_ANSWER = "답-문장: 예산은 500만원으로 승인됐습니다"


class _AlwaysUnfaithful:
    """근거를 하나도 못 찾은 심판입니다. ragas 호출부의 시그니처만 흉내 냅니다."""

    async def single_turn_ascore(self, sample: Any) -> float:
        return 0.0


def _case(name: str = "faithfulness-message") -> ChatCase:
    turn = Turn(
        user="이 회의에서 무엇이 정해졌나요?",
        must_mention=["롤백"],
        must_not_mention=[],
        must_not_match=[],
        tools=[],
        forbid=[],
        pairs=[],
        signals_unknown=False,
        tool_args={},
    )
    return ChatCase(
        name=name,
        why="실패 메시지가 무엇을 남기는지 보는 합성 케이스입니다",
        profile="note",
        kind="personal",
        integrations=(),
        external=(),
        approves=False,
        reasoning_ceiling=0,
        note=None,
        note_bodies={},
        workspace_notes=[],
        search_hits=[],
        search_returns="",
        turns=(turn,),
    )


async def _run_chat(case: ChatCase) -> list[TurnRun]:
    return [TurnRun(_ANSWER, [], [], None, [_CONTEXT])]


async def test_문턱_아래면_실패_메시지에_근거_코퍼스가_실린다() -> None:
    """이게 빠지면 다음 회차가 케이스가 틀린 건지 답이 벗어난 건지 못 가릅니다."""
    with pytest.raises(AssertionError) as failure:
        await faithfulness_gate(_run_chat, _AlwaysUnfaithful(), _case())

    assert _CONTEXT in str(failure.value)


async def test_문턱_아래면_실패_메시지에_답도_같이_남는다() -> None:
    """근거만 남으면 무엇이 근거를 벗어났는지가 안 보입니다."""
    with pytest.raises(AssertionError) as failure:
        await faithfulness_gate(_run_chat, _AlwaysUnfaithful(), _case())

    assert _ANSWER in str(failure.value)


async def test_문턱에서_내린_케이스는_0점이어도_안_터진다() -> None:
    """게이트를 내린 것이 실제로 내려갔는지 봅니다. 이름 하나로 갈리는 분기입니다."""
    name = next(iter(SCORED_NOT_GATED))

    await faithfulness_gate(_run_chat, _AlwaysUnfaithful(), _case(name))


def test_문턱에서_내린_이름이_실재하는_케이스다() -> None:
    """케이스 이름이 바뀌면 면제가 조용히 죽습니다. 게이트가 도로 걸린 것을 아무도 모릅니다."""
    names = {case.name for case in CHAT_CASES}

    assert SCORED_NOT_GATED <= names


async def test_채점_대상인데_근거가_비면_실패한다() -> None:
    """빈 캡처를 건너뛰면 채점 0건으로 초록이 됩니다. 그 자리가 살아 있는지 봅니다."""

    async def empty_contexts(case: ChatCase) -> list[TurnRun]:
        return [TurnRun(_ANSWER, [], [], None, [])]

    with pytest.raises(AssertionError, match="근거 캡처가 비었습니다"):
        await faithfulness_gate(empty_contexts, _AlwaysUnfaithful(), _case())
