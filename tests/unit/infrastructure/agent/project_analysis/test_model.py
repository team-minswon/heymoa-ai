import asyncio
import json
import logging
from dataclasses import replace
from typing import Any
from unittest.mock import Mock

import pytest
from tests.unit.application.project_analysis import test_references as references
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.infrastructure.agent.analysis.outputs.project_summary import (
    ApprovedOnlySummaryOutput,
    SummaryOutput,
)
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator, _schema_for
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.project import render_project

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


def summary(revision: int = 1) -> dict[str, Any]:
    return {
        "statements": [
            {
                "section": "DIRECTION",
                "title": "현재 방향",
                "explanation": "원본 기준 설명",
                "sources": [
                    {"type": "APPROVED", "number": 1, "revision": revision, "evidence": [1]}
                ],
            }
        ],
        "criteria": "원본",
        "unavailable_reason": None,
    }


async def test_요약_호출에는_승인본만_들어갑니다(inputs: ProjectInputDto) -> None:
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "근거 부족"})
    generator, registry = build(model)
    result = await generator.summarize(inputs.project, Tsid(500))
    assert result == ProjectSummaryDto((), "원본", "근거 부족")
    assert list(json.loads(model.messages[-1].content)) == ["project"]
    registry.chat_model.assert_called_once_with(
        load_policies().project_analysis.concept_summary, max_retries=0
    )
    assert model.options == {"method": "json_schema", "include_raw": True}


async def test_예산_초과는_입력_절단이나_모델_호출_없이_거절합니다(inputs: ProjectInputDto) -> None:
    generator, registry = build(Model({}), max_input_characters=1)
    with pytest.raises(ProjectInputTooLargeError):
        await generator.summarize(inputs.project, Tsid(500))
    registry.chat_model.assert_not_called()


async def test_예산_초과는_렌더_크기와_상한을_로그에_남깁니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    """거절만 하고 크기를 안 남기면 왜 막혔는지 로그로는 알 수 없습니다."""
    generator, _ = build(Model({}), max_input_characters=1)
    with caplog.at_level(logging.INFO), pytest.raises(ProjectInputTooLargeError):
        await generator.summarize(inputs.project, Tsid(500))
    assert f"rendered={len(render_project(inputs.project))}" in caplog.text
    assert "limit=1" in caplog.text


async def test_요약의_시간_제한을_적용합니다(inputs: ProjectInputDto) -> None:
    spec = load_policies().project_analysis.concept_summary.model_copy(
        update={"timeout_seconds": 0.01}
    )
    generator, _ = build(Model({}, pause=True), concept_summary=spec)
    with pytest.raises(TimeoutError):
        await generator.summarize(inputs.project, Tsid(500))


async def test_외부_취소는_결과로_바꾸지_않습니다(inputs: ProjectInputDto) -> None:
    generator, _ = build(Model({}, pause=True))
    task = asyncio.create_task(generator.summarize(inputs.project, Tsid(500)))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("invalid", ["missing", "revision", "private-body"])
async def test_출력_실패는_빈_성공으로_숨기거나_본문을_로그에_쓰지_않습니다(
    inputs: ProjectInputDto, invalid: str, caplog: pytest.LogCaptureFixture
) -> None:
    output = summary()
    if invalid == "missing":
        del output["criteria"]
    elif invalid == "revision":
        output = summary(revision=999)
    else:
        output["private-body"] = "비공개 원본 본문"
    generator, _ = build(Model(output))
    with pytest.raises(ValueError):
        await generator.summarize(inputs.project, Tsid(500))
    assert "error_type=" in caplog.text and "비공개 원본 본문" not in caplog.text


async def test_실패는_어느_규칙을_어겼는지_남깁니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    """`INVALID_OUTPUT` 하나가 다섯 갈래를 덮는다. 사유가 없으면 로그로는 못 가른다."""
    generator, _ = build(Model({"statements": [], "criteria": "", "unavailable_reason": None}))
    with caplog.at_level(logging.WARNING), pytest.raises(ValueError) as raised:
        await generator.summarize(inputs.project, Tsid(500))
    assert f"reason={raised.value}" in caplog.text


def test_설명이_없으면_설명_인용을_제시하지_않습니다(inputs: ProjectInputDto) -> None:
    """제시하면 모델이 인용하고 검증이 반드시 거절한다 — 없는 설명을 인용하라고 권한 셈이다."""
    blank = replace(inputs.project, description="   ")

    schema = _schema_for(blank)

    assert schema is ApprovedOnlySummaryOutput
    assert "DescriptionOutput" not in json.dumps(schema.model_json_schema(), ensure_ascii=False)
    assert _schema_for(replace(inputs.project, description="프로젝트 설명")) is SummaryOutput


def _mixed() -> dict[str, Any]:
    """revision 이 다른 인용 하나가 섞인 출력입니다."""
    output = summary()
    output["statements"][0]["sources"].append(
        {"type": "APPROVED", "number": 2, "revision": 999, "evidence": [1]}
    )
    return output


async def test_버린_인용_수를_실행_지표에_남깁니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    generator, _ = build(Model(_mixed()))
    with caplog.at_level(logging.INFO):
        await generator.summarize(inputs.project, Tsid(500))
    assert "dropped_unknown=1" in caplog.text


async def test_근거_없는_항목_인용은_unsupported_로_셉니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    """근거 없는 항목 인용은 입력에 없는 번호가 아니라 받쳐 주지 않는 인용입니다."""
    project = replace(
        inputs.project,
        items=(inputs.project.items[0], replace(inputs.project.items[1], evidence=())),
    )
    output = summary()
    output["statements"][0]["sources"].append(
        {"type": "APPROVED", "number": 2, "revision": 2, "evidence": [1]}
    )
    generator, _ = build(Model(output))
    with caplog.at_level(logging.INFO):
        await generator.summarize(project, Tsid(500))
    assert "dropped_unknown=0 dropped_duplicated=0 dropped_overflowed=0 dropped_unsupported=1" in (
        caplog.text
    )


async def test_버린_인용의_사유를_경고로_남깁니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    generator, _ = build(Model(_mixed()))
    with caplog.at_level(logging.WARNING):
        await generator.summarize(inputs.project, Tsid(500))
    assert "dropped=1 reasons=승인항목 revision이 모델 입력과 다릅니다" in caplog.text


async def test_인용_버림_경고에는_모델이_쓴_글이_실리지_않습니다(
    inputs: ProjectInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    output = _mixed()
    output["statements"][0]["title"] = "비공개 제목"
    output["statements"][0]["explanation"] = "비공개 원본 본문"
    generator, _ = build(Model(output))
    with caplog.at_level(logging.WARNING):
        await generator.summarize(inputs.project, Tsid(500))
    assert "비공개" not in caplog.text
