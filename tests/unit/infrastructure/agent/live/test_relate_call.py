import asyncio
import json
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import ValidationError

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.services.live_link.relation_request import build_relate_request
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.agent.live.link.relate_checks import (
    RelateChecks,
    project_checks,
    relate_output,
    render_relate_request,
)
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

A = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", "싸요")
B = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사를 바꾼다", (2,), "", "바꿉시다")
POLICIES = load_policies()
REQUEST = build_relate_request([B], [A], {B.id: (A.id,)}, POLICIES.relations)


def _check(number: int, verdict: str = "VALID") -> dict[str, str]:
    return {
        "field": REQUEST.candidates[number - 1].rule.field,
        "number": str(number),
        "target_assertion": "공급사를 바꾼다",
        "target_role": "특정 선택",
        "test": "선택의 이점",
        "basis": "실제 단가가 낮아 그 선택의 비용상 근거입니다.",
        "verdict": verdict,
    }


LINKED = {"checks": [_check(1), _check(2, "INVALID")]}


def test_입력은_명제의_종류와_본문과_발화를_유지한다() -> None:
    props = json.loads(render_relate_request(REQUEST))["props"]
    assert props[0] == {
        "id": "P1",
        "kind": "INSIGHT",
        "content": A.content,
        "quote": A.evidence_text,
    }


def test_후보의_출발과_도착을_명시하고_전역_번호를_사용한다() -> None:
    questions = json.loads(render_relate_request(REQUEST))["questions"]
    assert questions["supports"] == [{"number": "1", "s": "P1", "t": "P2"}]
    assert questions["challenges"] == [{"number": "2", "s": "P1", "t": "P2"}]


def test_누락_칸만_미판정으로_남기고_정상_간선을_보존한다() -> None:
    result = project_checks(REQUEST, RelateChecks.model_validate({"checks": [_check(1)]}))
    assert result is not None
    assert (result.edges, result.unavailable) == ((REQUEST.candidates[0].edge,), frozenset({B.id}))


def test_같은_판정의_중복은_한_관계가_된다() -> None:
    output = RelateChecks.model_validate({"checks": [_check(1), _check(1), _check(2, "INVALID")]})
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == (REQUEST.candidates[0].edge,)


def test_충돌한_칸은_버리고_다른_종류의_정상_판정은_남긴다() -> None:
    output = RelateChecks.model_validate({"checks": [_check(1), _check(1, "INVALID"), _check(2)]})
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == (REQUEST.candidates[1].edge,)


def test_정보부족은_정상_판정이지만_관계로_남기지_않는다() -> None:
    output = RelateChecks.model_validate(
        {"checks": [_check(1, "INSUFFICIENT"), _check(2, "INVALID")]}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and (result.edges, result.unavailable) == ((), frozenset())


def test_모든_칸이_미판정이면_빈_성공으로_바꾸지_않는다() -> None:
    assert project_checks(REQUEST, RelateChecks(checks=[])) is None


class _Model:
    """구조화 출력 자리에서 정해 둔 답이나 예외를 차례로 냅니다."""

    def __init__(self, *outputs: dict[str, Any] | BaseException | None) -> None:
        self.outputs = list(outputs)
        self.calls = 0

    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda[Any, Any]:
        async def invoke(_: Any) -> dict[str, Any]:
            self.calls += 1
            output = self.outputs.pop(0)
            if isinstance(output, BaseException):
                raise output
            return {"raw": AIMessage(content=""), "parsed": output}

        return RunnableLambda(invoke)


def _linker(model: _Model) -> LangChainRelationLinker:
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return LangChainRelationLinker(
        POLICIES.agendas.relation, 3, registry, StaticPrompts(POLICIES.prompt_fallbacks)
    )


async def test_일시_장애가_시도를_다_쓰면_올린다() -> None:
    model = _Model(TimeoutError("1"), TimeoutError("2"), TimeoutError("3"))
    with pytest.raises(LiveModelRetryableError):
        await _linker(model).link_relations(REQUEST, "run")


async def test_일시_장애_뒤_답이_오면_그_답을_쓴다() -> None:
    answer = await _linker(_Model(TimeoutError("1"), LINKED)).link_relations(REQUEST, "run")
    assert answer is not None and answer.edges == (REQUEST.candidates[0].edge,)


async def test_못_읽은_답이_이어지면_실패로_돌려준다() -> None:
    assert await _linker(_Model(None, None, None)).link_relations(REQUEST, "run") is None


async def test_일시_장애가_아닌_실패는_다시_부르지_않는다() -> None:
    model = _Model(ValueError("bad request"), LINKED)
    with pytest.raises(ValueError):
        await _linker(model).link_relations(REQUEST, "run")
    assert model.calls == 1


@pytest.mark.parametrize("wrong", [{"checks": []}, {"r": []}])
async def test_누락이나_구형_답은_다시_부른다(wrong: dict[str, Any]) -> None:
    model = _Model(wrong, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None) == (2, True)


async def test_일부_행의_형식이_틀린_응답은_정상_행도_부분_파싱하지_않는다() -> None:
    malformed = {"checks": [_check(1), {**_check(2), "number": "99"}]}
    rejected = {"checks": [_check(1, "INVALID"), _check(2, "INVALID")]}
    model = _Model(malformed, rejected)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None and answer.edges) == (2, ())


async def test_부분_미판정은_재호출하지_않고_정상_간선을_돌려준다() -> None:
    model = _Model({"checks": [_check(1)]}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (
        model.calls,
        None if answer is None else (answer.edges, answer.unavailable),
    ) == (1, ((REQUEST.candidates[0].edge,), frozenset({B.id})))


async def test_취소는_빈_답이나_재시도_실패로_바꾸지_않는다() -> None:
    model = _Model(asyncio.CancelledError(), LINKED)
    with pytest.raises(asyncio.CancelledError):
        await _linker(model).link_relations(REQUEST, "run")


def test_후보_번호_범위_밖의_응답은_스키마가_거절한다() -> None:
    with pytest.raises(ValidationError):
        relate_output(["supports"], ["1"]).model_validate(
            {"checks": [{**_check(1), "number": "99"}]}
        )


@pytest.mark.parametrize("attribute", ["target_assertion", "target_role", "test", "basis"])
def test_판단_근거가_빈_칸은_유효라고_적혀도_저장하지_않는다(attribute: str) -> None:
    output = RelateChecks.model_validate(
        {"checks": [{**_check(1), attribute: "  "}, _check(2, "INVALID")]}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == () and B.id in result.unavailable


def test_다른_종류의_번호를_바꿔_쓰면_해당_후보의_답으로_보지_않는다() -> None:
    output = RelateChecks.model_validate(
        {"checks": [{**_check(1), "field": "challenges"}, _check(2)]}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == (REQUEST.candidates[1].edge,)
    assert B.id in result.unavailable


def test_중복_질문을_합쳐도_미판정_끝점인_새_명제_둘_다_미처리로_남긴다() -> None:
    request = build_relate_request([A, B], [], {A.id: (B.id,), B.id: (A.id,)}, POLICIES.relations)
    output = RelateChecks.model_validate({"checks": [_check(1)]})
    result = project_checks(request, output)
    assert result is not None and result.unavailable == frozenset({A.id, B.id})
