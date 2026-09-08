import asyncio
import json
from typing import Any
from unittest.mock import Mock

import pytest
from tests.unit.application.project_analysis import test_references as references
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.nodes import Capability
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

meeting = references.meeting
snapshot = references.snapshot
inputs = references.inputs


def build(model: Model, **updates: Any) -> tuple[LangChainProjectGenerator, Mock]:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return LangChainProjectGenerator(
        policies.project_analysis.model_copy(update=updates),
        registry,
        StaticPrompts(policies.prompt_fallbacks),
    ), registry


def comparison() -> dict[str, Any]:
    return {
        "relations": [],
        "updates": [],
        "additions": [],
        "limitations": [],
        "unresolved": [
            {"item": {"number": number, "revision": 1}, "reason": "추가 확인 필요"}
            for number in (1, 2)
        ],
    }


async def test_비교는_현재_검토본_번호와_실제_참조를_연결합니다(inputs: ProjectInput) -> None:
    model = Model(comparison())
    generator, registry = build(model)
    result = await generator.compare(inputs, Tsid(500))
    assert inputs.meeting is not None and inputs.meeting.review is not None
    assert [item.item for item in result.unresolved] == [
        item.reference for item in inputs.meeting.review.items if item.included
    ]
    registry.chat_model.assert_called_once_with(
        load_policies().project_analysis.comparison, max_retries=0
    )
    assert model.options == {"method": "json_schema", "strict": True, "include_raw": True}


async def test_요약_호출에는_회의_자료가_들어가지_않습니다(inputs: ProjectInput) -> None:
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "근거 부족"})
    generator, registry = build(model)
    result = await generator.summarize(inputs.project, Tsid(500))
    assert result == ProjectSummary((), "원본", "근거 부족")
    assert json.loads(model.messages[-1].content)["meeting"] is None
    registry.chat_model.assert_called_once_with(
        load_policies().project_analysis.concept_summary, max_retries=0
    )


@pytest.mark.parametrize("purpose", ["comparison", "concept_summary"])
async def test_예산_초과는_입력_절단이나_모델_호출_없이_거절합니다(
    inputs: ProjectInput, purpose: str
) -> None:
    generator, registry = build(Model({}), max_input_characters=1)
    with pytest.raises(ProjectInputTooLargeError):
        if purpose == "comparison":
            await generator.compare(inputs, Tsid(500))
        else:
            await generator.summarize(inputs.project, Tsid(500))
    registry.chat_model.assert_not_called()


@pytest.mark.parametrize("purpose", ["comparison", "concept_summary"])
async def test_각_목적의_시간_제한을_적용합니다(inputs: ProjectInput, purpose: str) -> None:
    policy = load_policies().project_analysis
    spec = getattr(policy, purpose).model_copy(update={"timeout_seconds": 0.01})
    generator, _ = build(Model({}, pause=True), **{purpose: spec})
    with pytest.raises(TimeoutError):
        if purpose == "comparison":
            await generator.compare(inputs, Tsid(500))
        else:
            await generator.summarize(inputs.project, Tsid(500))


async def test_외부_취소는_결과로_바꾸지_않습니다(inputs: ProjectInput) -> None:
    generator, _ = build(Model({}, pause=True))
    task = asyncio.create_task(generator.compare(inputs, Tsid(500)))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("invalid", ["missing", "revision", "private-body"])
async def test_출력_실패는_빈_성공으로_숨기거나_본문을_로그에_쓰지_않습니다(
    inputs: ProjectInput, invalid: str, caplog: pytest.LogCaptureFixture
) -> None:
    output = comparison()
    if invalid == "missing":
        del output["updates"]
    elif invalid == "revision":
        output["unresolved"][0]["item"]["revision"] = 999
    else:
        output["private-body"] = "비공개 원본 본문"
    generator, _ = build(Model(output))
    with pytest.raises(ValueError):
        await generator.compare(inputs, Tsid(500))
    assert "error_type=" in caplog.text and "비공개 원본 본문" not in caplog.text


def test_두_호출의_프롬프트와_구조화_출력을_기동에서_확인합니다() -> None:
    policies = load_policies()
    for spec in (policies.project_analysis.comparison, policies.project_analysis.concept_summary):
        assert spec in policies.call_sites()
        assert Capability.STRUCTURED_OUTPUTS in spec.required_capabilities()
        assert policies.prompt_fallbacks[spec.prompt]
