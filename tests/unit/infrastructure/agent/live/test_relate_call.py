from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import ValidationError

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateRequestDto, Stance
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.link.relate_call import (
    LangChainRelationLinker,
    _to_answer,
    relate_output,
    render_relate_request,
)
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

A = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", "싸요")
B = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사를 바꾼다", (2,), "", "바꿉시다")
REQUEST = RelateRequestDto((A, B), {B.id: (A.id,)})


def test_입력은_결정마다_후보_사실을_한_줄로_싣는다() -> None:
    assert render_relate_request(REQUEST).endswith("RELATION_CANDIDATES:\nP2: P1")


def test_요약에는_화자_없이_인용_발화를_붙인다() -> None:
    assert "P1 (INSIGHT) 단가가 낮다 — 인용 싸요" in render_relate_request(REQUEST)


def _answer(*facts: dict[str, str]) -> Any:
    output = relate_output(["P2"], ["P1", "P2"]).model_validate(
        {"r": [{"n": "P2", "c": "공급사 교체", "p": list(facts)}]}
    )
    return _to_answer(output, {"P1": A.id, "P2": B.id})


def test_대안의_단점도_이유로_센다() -> None:
    assert _answer({"i": "P1", "w": "대안 단점"}).cells[0].stance is Stance.FOR


def test_선택의_단점은_이유가_아니다() -> None:
    assert _answer({"i": "P1", "w": "선택 단점"}).cells[0].stance is not Stance.FOR


def test_넘친_사실은_거절하지_않고_앞의_넷만_쓴다() -> None:
    assert len(_answer(*({"i": "P1", "w": "장점"} for _ in range(6))).cells) == 4


class _Model:
    """구조화 출력 자리에서 정해 둔 답이나 예외를 차례로 냅니다."""

    def __init__(self, *outputs: dict[str, Any] | Exception | None) -> None:
        self.outputs = list(outputs)
        self.calls = 0

    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda[Any, Any]:
        async def invoke(_: Any) -> dict[str, Any]:
            self.calls += 1
            output = self.outputs.pop(0)
            if isinstance(output, Exception):
                raise output
            return {"raw": AIMessage(content=""), "parsed": output}

        return RunnableLambda(invoke)


def _linker(model: _Model) -> LangChainRelationLinker:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return LangChainRelationLinker(
        policies.agendas.relation, 3, registry, StaticPrompts(policies.prompt_fallbacks)
    )


LINKED = {"r": [{"n": "P2", "c": "공급사 교체", "p": [{"i": "P1", "w": "장점"}]}]}


async def test_일시_장애가_시도를_다_쓰면_올린다() -> None:
    """빈 답으로 돌려주면 부르는 쪽이 새 명제를 본 것으로 남겨 다시 묻지 않습니다."""
    model = _Model(TimeoutError("1"), TimeoutError("2"), TimeoutError("3"))
    with pytest.raises(LiveModelRetryableError):
        await _linker(model).link_relations(REQUEST, "run")


async def test_일시_장애_뒤_답이_오면_그_답을_쓴다() -> None:
    answer = await _linker(_Model(TimeoutError("1"), LINKED)).link_relations(REQUEST, "run")
    assert answer is not None and answer.cells[0].fact == A.id


async def test_못_읽은_답이_이어지면_빈_결과다() -> None:
    assert await _linker(_Model(None, None, None)).link_relations(REQUEST, "run") is None


async def test_장애가_풀린_뒤_못_읽은_답으로_끝나면_빈_결과다() -> None:
    """모델에 닿은 마지막 답이 빈 답이면 장애가 아니라 「못 읽음」입니다. 올리면 같은 구간을 다시 삽니다."""
    model = _Model(TimeoutError("1"), None, None)
    assert await _linker(model).link_relations(REQUEST, "run") is None


async def test_일시_장애가_아닌_실패는_다시_부르지_않는다() -> None:
    model = _Model(ValueError("bad request"), LINKED)
    with pytest.raises(ValueError):
        await _linker(model).link_relations(REQUEST, "run")


def test_결정이_아닌_번호에_답한_칸은_스키마가_거절한다() -> None:
    with pytest.raises(ValidationError):
        relate_output(["P2"], ["P1", "P2"]).model_validate({"r": [{"n": "P1", "c": "", "p": []}]})


async def test_스키마에_어긋난_답은_못_읽은_답으로_다시_부른다() -> None:
    """스키마를 강제하지 않는 공급자가 결정이 아닌 번호로 답한 자리입니다."""
    model = _Model({"r": [{"n": "P1", "c": "", "p": []}]}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None) == (2, True)


async def test_결정의_칸이_빠지면_다시_부른다() -> None:
    """받으면 빠진 결정의 새 사실이 본 것으로 남아 다시 묻지 않습니다."""
    model = _Model({"r": []}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None) == (2, True)


async def test_결정_칸이_겹치면_다시_부른다() -> None:
    """같은 결정에 두 칸이 오면 어느 칸이 답인지 가릴 수 없습니다."""
    cell = {"n": "P2", "c": "공급사 교체", "p": [{"i": "P1", "w": "장점"}]}
    model = _Model({"r": [cell, cell]}, LINKED)
    await _linker(model).link_relations(REQUEST, "run")
    assert model.calls == 2


async def test_사실의_쪽이_정한_말_밖이면_못_읽은_답으로_다시_부른다() -> None:
    """정한 말 밖의 쪽을 이유로 셀지 말지 코드가 정할 수 없습니다."""
    model = _Model({"r": [{"n": "P2", "c": "교체", "p": [{"i": "P1", "w": "유리"}]}]}, LINKED)
    await _linker(model).link_relations(REQUEST, "run")
    assert model.calls == 2
