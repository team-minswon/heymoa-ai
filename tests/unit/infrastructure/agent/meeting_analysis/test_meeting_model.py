import asyncio
import json
from dataclasses import replace
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.meeting_output import EvaluationOutput, RelationOutput
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting import render_meeting


class Model:
    def __init__(self, output: dict[str, Any], *, pause: bool = False):
        self.output = output
        self.pause = pause
        self.messages: list[Any] = []
        self.options: dict[str, Any] = {}

    def with_structured_output(self, schema: Any, **options: Any) -> RunnableLambda[Any, Any]:
        self.options = options

        async def invoke(messages: list[Any]) -> dict[str, Any]:
            self.messages = messages
            if self.pause:
                await asyncio.Event().wait()
            try:
                parsed = schema.model_validate_json(json.dumps(self.output))
            except ValueError as error:
                return {"raw": AIMessage(content=""), "parsed": None, "parsing_error": error}
            return {"raw": AIMessage(content=""), "parsed": parsed, "parsing_error": None}

        return RunnableLambda(invoke)


def build(model: Model, **updates: Any) -> LangChainMeetingGenerator:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return LangChainMeetingGenerator(
        policies.meeting_analysis.model_copy(update=updates),
        registry,
        StaticPrompts(policies.prompt_fallbacks),
    )


def link() -> dict[str, Any]:
    return {
        "source": {"number": 2, "revision": 1},
        "target": {"number": 3, "revision": 1},
        "kind": "EXECUTES",
        "judgment": "PROPOSED",
        "reason": "결정의 실행 항목입니다.",
        "citations": [1],
    }


async def test_정상_빈_관계와_구조화_출력_설정을_유지합니다(meeting: MeetingInput) -> None:
    model = Model({"contexts": [], "relations": []})
    result = await build(model).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))
    assert (result, model.options) == (
        RelationResult((), ()),
        {"method": "json_schema", "strict": True, "include_raw": True},
    )


@pytest.mark.parametrize(
    "change",
    ["unknown", "revision", "direction", "no_evidence", "missing", "wrong_number", "retracted"],
)
async def test_잘못된_출력은_정상_관계_없음으로_바뀌지_않습니다(
    meeting: MeetingInput, change: str
) -> None:
    item = link()
    if change == "unknown":
        item["citations"] = [999]
    if change == "revision":
        item["source"]["revision"] = 2
    if change == "direction":
        item["kind"] = "BACKGROUND"
    if change == "no_evidence":
        item["citations"] = []
    if change == "wrong_number":
        item["source"]["number"] = True
    if change == "retracted":
        item["source"]["number"] = 5
    output = {"contexts": [], "relations": [item]}
    if change == "missing":
        del output["relations"]
    with pytest.raises(ValueError):
        await build(Model(output)).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))


async def test_입력_예산_초과는_전체를_자르거나_모델을_부르지_않습니다(
    meeting: MeetingInput,
) -> None:
    model = Model({"contexts": [], "relations": []})
    with pytest.raises(MeetingInputTooLargeError):
        await build(model, max_input_characters=1).generate_region(
            meeting, AnalysisRegion.RELATIONS, Tsid(401)
        )
    assert model.messages == []


async def test_모델_대기는_영역_시간_한도에서_끝납니다(meeting: MeetingInput) -> None:
    spec = load_policies().meeting_analysis.relations.model_copy(update={"timeout_seconds": 0.01})
    with pytest.raises(TimeoutError):
        await build(Model({}, pause=True), relations=spec).generate_region(
            meeting, AnalysisRegion.RELATIONS, Tsid(401)
        )


async def test_평가_불가는_오류와_구분합니다(meeting: MeetingInput) -> None:
    result = await build(
        Model(
            {
                "observations": [],
                "scope": "현재 회의",
                "criteria": "원본 근거",
                "unavailable_reason": "근거 부족",
            }
        )
    ).generate_region(meeting, AnalysisRegion.EVALUATION, Tsid(401))
    assert isinstance(result, EvaluationResult) and result.unavailable_reason == "근거 부족"


def test_렌더는_철회와_해결된_질문을_포함한_원본_순서를_보존합니다(meeting: MeetingInput) -> None:
    rendered = json.loads(render_meeting(meeting))
    assert (
        [item["content"] for item in rendered["proposals"]],
        [item["close_reason"] for item in rendered["proposals"]],
        [item["text"] for item in rendered["utterances"]],
    ) == (
        [item.content for item in meeting.proposals],
        [item.close_reason for item in meeting.proposals],
        [item.text for item in meeting.utterances],
    )


def test_출력_스키마는_중첩_필드도_누락과_추가를_허용하지_않습니다() -> None:
    schemas = [RelationOutput.model_json_schema(), EvaluationOutput.model_json_schema()]
    objects = [
        item
        for schema in schemas
        for item in [schema, *schema.get("$defs", {}).values()]
        if item.get("type") == "object"
    ]
    assert all(
        item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])
        for item in objects
    )


async def test_명제와_전사_번호를_실제_원본_참조로_되돌립니다(meeting: MeetingInput) -> None:
    result = await build(Model({"contexts": [], "relations": [link()]})).generate_region(
        meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(result, RelationResult) and (
        result.relations[0].source,
        result.relations[0].target,
        result.relations[0].citations,
    ) == (
        meeting.proposals[1].reference,
        meeting.proposals[2].reference,
        (meeting.utterances[0].id,),
    )


@pytest.mark.parametrize(
    "kind,source,target,citations",
    [
        ("BELONGS_TO", 2, 8, [1, 5]),
        ("BELONGS_TO", 6, 8, [3, 5]),
        ("REPORTS_PROGRESS", 9, 3, [6]),
        ("SUPPORTS_DECISION", 10, 2, [7]),
    ],
)
async def test_추가_관계를_생성해도_원본_종류와_상태는_유지합니다(
    structured_meeting: MeetingInput, kind: str, source: int, target: int, citations: list[int]
) -> None:
    before = structured_meeting.proposals
    item = {
        **link(),
        "kind": kind,
        "source": {"number": source, "revision": 1},
        "target": {"number": target, "revision": 1},
        "citations": citations,
    }
    result = await build(Model({"contexts": [], "relations": [item]})).generate_region(
        structured_meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(result, RelationResult) and (
        result.relations[0].source,
        result.relations[0].target,
        result.relations[0].kind.value,
        structured_meeting.proposals,
    ) == (before[source - 1].reference, before[target - 1].reference, kind, before)


@pytest.mark.parametrize(
    "failure", ["retracted_agenda", "missing_agenda", "no_evidence", "reversed"]
)
async def test_안건_소속도_실제_대상과_근거가_필요합니다(
    structured_meeting: MeetingInput, failure: str
) -> None:
    inputs = structured_meeting
    item = {
        **link(),
        "kind": "BELONGS_TO",
        "target": {"number": 8, "revision": 1},
        "citations": [5],
    }
    if failure == "retracted_agenda":
        proposals = list(inputs.proposals)
        proposals[7] = replace(
            proposals[7], status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED
        )
        inputs = replace(inputs, proposals=tuple(proposals))
    elif failure == "missing_agenda":
        item["target"]["number"] = 99
    elif failure == "no_evidence":
        item["citations"] = []
    elif failure == "reversed":
        item["source"], item["target"] = item["target"], item["source"]
    with pytest.raises(ValueError):
        await build(Model({"contexts": [], "relations": [item]})).generate_region(
            inputs, AnalysisRegion.RELATIONS, Tsid(401)
        )
