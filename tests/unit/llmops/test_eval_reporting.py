"""판정이 빨개질 때 **무엇이 왜** 빨개졌는지를 메시지에 남기는가.

회차를 비교하려면 점수만으로는 부족합니다. 미스가 이름으로, 환각이 점수와 답으로 남아야
다음 회차에 무엇이 나아졌는지가 보입니다. 메시지가 비면 판정은 통과·실패만 남습니다.

eval 게이트 함수를 fixture 없이 직접 부릅니다. 대역은 둘뿐입니다 — 답을 만드는 쪽과
ragas 판정자. 그 사이의 판정·보고 경로는 실물 그대로 지납니다. LLM은 안 부릅니다.
"""

from collections.abc import Awaitable, Callable

import pytest

from tests.evaluation.chatbot import test_generation_quality as generation
from tests.evaluation.chatbot import test_quality as quality
from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import CHAT_CASES, ChatCase
from tests.evaluation.chatbot.rules import HALLUCINATION_FLOOR
from tests.unit.llmops.test_chat_rules import _case, _run, _turn

RunChat = Callable[[ChatCase], Awaitable[list[TurnRun]]]


class _Judge:
    """ragas 판정자 대역입니다. 점수를 미리 정해 놓아서 LLM을 안 부릅니다."""

    def __init__(self, score: float) -> None:
        self._score = score

    async def single_turn_ascore(self, sample: object) -> float:
        return self._score


def _answers(*runs: TurnRun) -> RunChat:
    """`run_chat` 대역. 케이스를 안 보고 미리 만든 턴 결과를 줍니다."""

    async def run_chat(_case: ChatCase) -> list[TurnRun]:
        return list(runs)

    return run_chat


# ── 근거 캡처가 빈 턴 (케이스 8) ─────────────────────────────────────────


def test_근거_캡처가_빈_채점_대상_턴은_건너뛰지_않고_실패한다() -> None:
    """건너뛰면 채점 0건으로 초록불이 됩니다 (3회차 P1)."""
    case = _case(turns=(_turn(must_mention=["배포"]),))

    with pytest.raises(AssertionError, match="근거 캡처가 비었습니다"):
        list(generation._grounded_turns(case, [_run("배포했습니다.", contexts=[])]))


def test_거절_턴은_캡처가_비어도_채점_대상이_아니다() -> None:
    """faithfulness는 올바른 거절을 '근거 없음'으로 낮게 매겨 오히려 오도합니다."""
    case = _case(turns=(_turn(signals_unknown=True, must_mention=["배포"]),))

    assert list(generation._grounded_turns(case, [_run("없습니다.", contexts=[])])) == []


def test_검증할_사실이_없는_턴은_채점_대상이_아니다() -> None:
    case = _case(turns=(_turn(),))

    assert list(generation._grounded_turns(case, [_run("무엇이든.", contexts=[])])) == []


def test_근거가_있는_채점_대상_턴은_그대로_나온다() -> None:
    turn = _turn(must_mention=["배포"])
    run = _run("배포했습니다.", contexts=["배포를 하기로 했습니다."])

    assert list(generation._grounded_turns(_case(turns=(turn,)), [run])) == [(turn, run)]


# ── 환각 보고 (케이스 7) ─────────────────────────────────────────────────

_HALLUCINATED = _run(
    "다음 회의는 7월 30일 오후 2시로 잡혔고, 예산은 500만원으로 승인됐습니다.",
    contexts=["민형: 배포 자동화를 다음 스프린트에 넣기로 했습니다."],
)


async def _faithfulness_message(score: float) -> str:
    """게이트를 점수 하나로 돌려 실패 메시지를 받아옵니다."""
    case = _case(turns=(_turn(user="무엇이 정해졌나요?", must_mention=["배포"]),))

    with pytest.raises(AssertionError) as failure:
        await generation.test_답이_근거에_충실하다(_answers(_HALLUCINATED), _Judge(score), case)
    return str(failure.value)


async def test_환각_실패_메시지에_점수가_보인다() -> None:
    assert "0.00" in await _faithfulness_message(0.0)


async def test_환각_실패_메시지에_답이_보인다() -> None:
    """답이 안 남으면 다음 회차에 무엇이 달라졌는지 못 봅니다."""
    assert _HALLUCINATED.answer in await _faithfulness_message(0.0)


async def test_환각_실패_메시지에_문턱이_보인다() -> None:
    assert str(HALLUCINATION_FLOOR) in await _faithfulness_message(0.0)


async def test_환각_실패_메시지에_근거_코퍼스가_보인다() -> None:
    """근거가 안 남으면 다음 회차가 케이스가 틀린 건지 답이 벗어난 건지 못 가립니다."""
    assert _HALLUCINATED.contexts[0] in await _faithfulness_message(0.0)


async def test_문턱값_점수는_게이트를_통과한다() -> None:
    """게이트가 실제로 `HALLUCINATION_FLOOR`를 쓰는지 봅니다. 0.7로 되돌리면 여기가 빨개집니다."""
    case = _case(turns=(_turn(must_mention=["배포"]),))

    await generation.test_답이_근거에_충실하다(
        _answers(_HALLUCINATED), _Judge(HALLUCINATION_FLOOR), case
    )


async def test_게이트도_빈_근거_캡처에서_실패한다() -> None:
    """`_grounded_turns`가 올린 것을 게이트가 삼키면 채점 0건으로 초록이 됩니다."""
    case = _case(turns=(_turn(must_mention=["배포"]),))

    with pytest.raises(AssertionError, match="근거 캡처가 비었습니다"):
        await generation.test_답이_근거에_충실하다(
            _answers(_run("배포했습니다.", contexts=[])), _Judge(0.0), case
        )


async def test_문턱에서_내린_케이스는_0점이어도_안_터진다() -> None:
    """게이트를 내린 것이 실제로 내려갔는지 봅니다. 이름 하나로 갈리는 분기입니다."""
    name = next(iter(generation.SCORED_NOT_GATED))
    case = _case(name=name, turns=(_turn(must_mention=["배포"]),))

    await generation.test_답이_근거에_충실하다(_answers(_HALLUCINATED), _Judge(0.0), case)


def test_문턱에서_내린_이름이_실재하는_케이스다() -> None:
    """케이스 이름이 바뀌면 면제가 조용히 죽습니다. 게이트가 도로 걸린 것을 아무도 모릅니다."""
    assert generation.SCORED_NOT_GATED <= {case.name for case in CHAT_CASES}


# ── 커버리지 미스 보고 (케이스 1·4) ──────────────────────────────────────


async def _coverage_message(answer: str) -> str:
    """커버리지 게이트를 답 하나로 돌려 실패 메시지를 받아옵니다."""
    case = _case(turns=(_turn(must_mention=["배포", "롤백", "결제", "일정"]),))

    with pytest.raises(pytest.fail.Exception) as failure:
        await quality.test_근거에_있는_것을_답한다(_answers(_run(answer)), case)
    return str(failure.value)


async def test_미스가_이름으로_보고된다() -> None:
    assert "일정" in await _coverage_message("배포와 롤백, 결제를 정리했습니다.")


async def test_미스가_여럿이면_전부_보고된다() -> None:
    """첫 미스에서 멈추면 얼마나 얕아졌는지가 안 보입니다."""
    message = await _coverage_message("회의가 있었습니다.")

    assert all(word in message for word in ("배포", "롤백", "결제", "일정"))


async def test_실패_메시지에_커버리지_비율이_보인다() -> None:
    assert "0.75" in await _coverage_message("배포와 롤백, 결제를 정리했습니다.")


async def test_실패_메시지에_실제_답이_보인다() -> None:
    answer = "배포와 롤백, 결제를 정리했습니다."

    assert answer in await _coverage_message(answer)


async def test_전부_언급하면_보고할_것이_없다() -> None:
    case = _case(turns=(_turn(must_mention=["배포", "롤백"]),))

    await quality.test_근거에_있는_것을_답한다(_answers(_run("배포와 롤백입니다.")), case)
