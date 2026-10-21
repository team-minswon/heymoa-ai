import asyncio
import json
from dataclasses import replace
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
from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.infrastructure.observability.test_model_references import _observer, _points

A = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", "싸요")
B = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사를 바꾼다", (2,), "", "바꿉시다")
POLICIES = load_policies()
REQUEST = build_relate_request([B], [A], {B.id: (A.id,)}, POLICIES.relations)


def _check(number: str, verdict: str = "VALID", basis: str = "근거가 확인됩니다") -> dict[str, str]:
    return {"number": number, "basis": basis, "verdict": verdict}


LINKED = {"checks": [_check("1"), _check("2", "INVALID")]}


def test_입력은_명제의_종류와_본문과_발화를_유지한다() -> None:
    rendered = json.loads(render_relate_request(REQUEST))
    prop = rendered["candidates"][0]["s"]
    assert {**prop, "quote": rendered["quotes"][prop["quote"]]} == {
        "id": "P1",
        "kind": "INSIGHT",
        "content": A.content,
        "quote": A.evidence_text,
    }


def test_후보의_출발과_도착을_명시하고_전역_번호를_사용한다() -> None:
    candidates = json.loads(render_relate_request(REQUEST))["candidates"]
    assert [
        (row["number"], row["field"], row["s"]["id"], row["t"]["id"]) for row in candidates
    ] == [("1", "supports", "P1", "P2"), ("2", "challenges", "P1", "P2")]


def test_누락_칸만_미판정으로_남기고_정상_간선을_보존한다() -> None:
    result = project_checks(REQUEST, RelateChecks.model_validate({"checks": [_check("1")]}))
    assert result is not None
    assert (result.edges, result.unavailable) == ((REQUEST.candidates[0].edge,), frozenset({B.id}))


def test_같은_판정의_중복은_한_관계가_된다() -> None:
    output = RelateChecks.model_validate(
        {"checks": [_check("1"), _check("1"), _check("2", "INVALID")]}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and result.edges == (REQUEST.candidates[0].edge,)


@pytest.mark.parametrize(
    "conflict", [("VALID", "INVALID"), ("VALID", "INSUFFICIENT"), ("INVALID", "INSUFFICIENT")]
)
def test_충돌한_칸은_미처리로_남기고_다른_종류의_정상_판정은_보존한다(
    conflict: tuple[str, str],
) -> None:
    output = RelateChecks.model_validate(
        {"checks": [_check("1", verdict) for verdict in conflict] + [_check("2")]}
    )
    result = project_checks(REQUEST, output)
    assert result is not None and (result.edges, result.unavailable) == (
        (REQUEST.candidates[1].edge,),
        frozenset({B.id}),
    )


def test_정보부족은_정상_판정이지만_관계로_남기지_않는다() -> None:
    output = RelateChecks.model_validate(
        {"checks": [_check("1", "INSUFFICIENT"), _check("2", "INVALID")]}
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
        self.requests: list[tuple[Any, dict[str, Any]]] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda[Any, Any]:
        self.requests.append((schema, kwargs))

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
        {"checks": []},
        {"checks": [_check(n, verdict) for n in ("1", "2") for verdict in ("VALID", "INVALID")]},
        {"checks": [_check(n, basis="") for n in ("1", "2")]},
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


@pytest.mark.parametrize("wrong", [{}, {"valid": ["1"], "invalid": ["2"], "insufficient": []}])
async def test_누락이나_구형_답은_다시_부른다(wrong: dict[str, Any]) -> None:
    model = _Model(wrong, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None) == (2, True)


@pytest.mark.parametrize(
    "wrong",
    [
        {"checks": [*LINKED["checks"], _check("99")]},
        {"checks": [*LINKED["checks"], _check("99", "INVALID")]},
        {"checks": [*LINKED["checks"], _check("99", "INSUFFICIENT")]},
        {**LINKED, "explanation": "성립합니다"},
        {"checks": [{**_check("1"), "field": "supports"}, _check("2", "INVALID")]},
        {"checks": [{"number": "1", "verdict": "VALID"}, _check("2", "INVALID")]},
    ],
)
async def test_후보밖_번호나_추가_키는_응답_전체를_거부한다(wrong: dict[str, Any]) -> None:
    rejected = {"checks": [_check("1", "INVALID"), _check("2", "INVALID")]}
    model = _Model(wrong, rejected)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (model.calls, answer is not None and answer.edges) == (2, ())


async def test_전부_정보부족이어도_재호출하지_않고_완료한_빈_판정을_돌려준다() -> None:
    model = _Model({"checks": [_check(n, "INSUFFICIENT") for n in ("1", "2")]}, LINKED)
    answer = await _linker(model).link_relations(REQUEST, "run")
    assert (
        model.calls,
        None if answer is None else (answer.edges, answer.unavailable),
    ) == (1, ((), frozenset()))


async def test_부분_미판정은_재호출하지_않고_정상_간선을_돌려준다() -> None:
    model = _Model({"checks": [_check("1")]}, LINKED)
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
    output = RelateChecks.model_validate({"checks": [_check("1")]})
    result = project_checks(request, output)
    assert result is not None and result.unavailable == frozenset({A.id, B.id})


@pytest.mark.parametrize("basis", ["", " \t\n"])
@pytest.mark.parametrize("verdict", ["VALID", "INVALID", "INSUFFICIENT"])
@pytest.mark.parametrize("duplicate", [False, True])
def test_빈_근거는_같은_후보의_정상_중복이_있어도_미판정으로_남긴다(
    basis: str, verdict: str, duplicate: bool
) -> None:
    checks = [_check("1", verdict, basis), _check("2")]
    if duplicate:
        checks.append(_check("1", verdict))
    result = project_checks(REQUEST, RelateChecks.model_validate({"checks": checks}))
    assert result is not None and (result.edges, result.unavailable) == (
        (REQUEST.candidates[1].edge,),
        frozenset({B.id}),
    )


async def test_스키마는_후보_수와_무관하게_같다() -> None:
    """스키마가 요청 맨 앞에 실려, 후보 수로 바뀌면 그 뒤 지시까지 캐시를 놓칩니다."""
    one = replace(REQUEST, candidates=REQUEST.candidates[:1])
    model = _Model(LINKED, {"checks": [_check("1")]})
    await _linker(model).link_relations(REQUEST, "note")
    await _linker(model).link_relations(one, "note")
    assert model.requests[0][0] == model.requests[1][0]


async def test_캐시_키가_요청에_실린다() -> None:
    model = _Model(LINKED)
    await _linker(model).link_relations(REQUEST, "note")
    assert model.requests[0][1]["prompt_cache_key"].startswith("live-relate:")


async def test_후보밖_번호로_버린_답을_관계_호출_지점으로_센다() -> None:
    references = Mock(spec=UnknownReferenceObserver)
    model = _Model({"checks": [*LINKED["checks"], _check("99")]}, LINKED)
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    linker = LangChainRelationLinker(
        POLICIES.agendas.relation, 3, registry, StaticPrompts(POLICIES.prompt_fallbacks), references
    )
    await linker.link_relations(REQUEST, "run")
    references.report_unknown.assert_called_once_with("live-relate")


async def test_후보밖_번호가_시도를_다_쓰면_빈_답이고_버린_답마다_센다() -> None:
    observer, reader = _observer()
    unknown = {"checks": [*LINKED["checks"], _check("99")]}
    model = _Model(unknown, unknown, unknown)
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    linker = LangChainRelationLinker(
        POLICIES.agendas.relation, 3, registry, StaticPrompts(POLICIES.prompt_fallbacks), observer
    )
    answer = await linker.link_relations(REQUEST, "run")
    assert (answer, _points(reader)) == (None, {"live-relate": 3})
