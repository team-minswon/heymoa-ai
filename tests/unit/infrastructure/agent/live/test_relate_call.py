import asyncio
import json
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.services.live_link.relation_request import build_relate_request
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.agent.live.link.relate_checks import (
    RelateChecks,
    project_checks,
    render_relate_request,
)
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

A = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", "싸요")
B = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사를 바꾼다", (2,), "", "바꿉시다")
POLICIES = load_policies()
REQUEST = build_relate_request([B], [A], {B.id: (A.id,)}, POLICIES.relations)


LINKED = {"valid": ["1"], "invalid": ["2"], "insufficient": []}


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
    result = project_checks(
        REQUEST, RelateChecks.model_validate({"valid": ["1"], "invalid": [], "insufficient": []})
    )
    assert result is not None
    assert (result.edges, result.unavailable) == ((REQUEST.candidates[0].edge,), frozenset({B.id}))


def test_같은_판정의_중복은_한_관계가_된다() -> None:
    output = RelateChecks.model_validate(
        {"valid": ["1", "1"], "invalid": ["2"], "insufficient": []}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == (REQUEST.candidates[0].edge,)


@pytest.mark.parametrize(
    "conflict", [("valid", "invalid"), ("valid", "insufficient"), ("invalid", "insufficient")]
)
def test_충돌한_칸은_미처리로_남기고_다른_종류의_정상_판정은_보존한다(
    conflict: tuple[str, str],
) -> None:
    verdicts = {key: ["1"] if key in conflict else [] for key in LINKED}
    verdicts["valid"].append("2")
    output = RelateChecks.model_validate(verdicts)
    result = project_checks(REQUEST, output)
    assert result is not None and (result.edges, result.unavailable) == (
        (REQUEST.candidates[1].edge,),
        frozenset({B.id}),
    )


def test_정보부족은_정상_판정이지만_관계로_남기지_않는다() -> None:
    output = RelateChecks.model_validate({"valid": [], "invalid": ["2"], "insufficient": ["1"]})
    result = project_checks(REQUEST, output)
    assert result is not None and (result.edges, result.unavailable) == ((), frozenset())


def test_모든_칸이_미판정이면_빈_성공으로_바꾸지_않는다() -> None:
    assert project_checks(REQUEST, RelateChecks(valid=[], invalid=[], insufficient=[])) is None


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


@pytest.mark.parametrize(
    "output",
    [
        None,
        {"valid": [], "invalid": [], "insufficient": []},
        {"valid": ["1", "2"], "invalid": ["1", "2"], "insufficient": []},
    ],
)
async def test_못_읽거나_전부_미판정인_답은_시도를_다_쓴_뒤_실패로_돌려준다(
    output: dict[str, Any] | None,
) -> None:
    model = _Model(output, output, output)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer) == (3, None)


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


@pytest.mark.parametrize(
    "wrong",
    [
        {"valid": ["1", "99"]},
        {"invalid": ["2", "99"]},
        {"insufficient": ["99"]},
        {"explanation": "성립합니다"},
    ],
)
async def test_후보밖_번호나_추가_키는_응답_전체를_거부한다(wrong: dict[str, Any]) -> None:
    malformed = {**LINKED, **wrong}
    rejected = {"valid": [], "invalid": ["1", "2"], "insufficient": []}
    model = _Model(malformed, rejected)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None and answer.edges) == (2, ())


async def test_전부_정보부족이어도_재호출하지_않고_완료한_빈_판정을_돌려준다() -> None:
    model = _Model({"valid": [], "invalid": [], "insufficient": ["1", "2"]}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (
        model.calls,
        None if answer is None else (answer.edges, answer.unavailable),
    ) == (1, ((), frozenset()))


async def test_부분_미판정은_재호출하지_않고_정상_간선을_돌려준다() -> None:
    model = _Model({"valid": ["1"], "invalid": [], "insufficient": []}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (
        model.calls,
        None if answer is None else (answer.edges, answer.unavailable),
    ) == (1, ((REQUEST.candidates[0].edge,), frozenset({B.id})))


async def test_취소는_빈_답이나_재시도_실패로_바꾸지_않는다() -> None:
    model = _Model(asyncio.CancelledError(), LINKED)
    with pytest.raises(asyncio.CancelledError):
        await _linker(model).link_relations(REQUEST, "run")


def test_중복_질문을_합쳐도_미판정_끝점인_새_명제_둘_다_미처리로_남긴다() -> None:
    request = build_relate_request([A, B], [], {A.id: (B.id,), B.id: (A.id,)}, POLICIES.relations)
    output = RelateChecks.model_validate({"valid": ["1"], "invalid": [], "insufficient": []})
    result = project_checks(request, output)
    assert result is not None and result.unavailable == frozenset({A.id, B.id})
