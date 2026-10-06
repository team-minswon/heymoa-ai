import asyncio
import json
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.refinement import LinkInputDto, LinkPurpose
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.application.services.meeting_analysis.relations.assignments import (
    select_assignment_windows,
)
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.relation_links import link_output
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies


class Model:
    def __init__(
        self,
        output: dict[str, Any],
        *,
        pause: bool = False,
        replies: dict[str, dict[str, Any]] | None = None,
        failures: list[BaseException] | None = None,
    ):
        self.output = output
        self.pause = pause
        self.replies = replies or {}
        self.failures = failures or []
        """출력 스키마 이름별 응답입니다. 한 영역이 호출을 여럿 부를 때 씁니다. 없는 이름은 `output` 입니다."""
        self.messages: list[Any] = []
        self.sent: dict[str, list[Any]] = {}
        """출력 스키마 이름별 마지막 입력입니다. `messages` 는 어느 호출이든 마지막 입력입니다."""
        self.options: dict[str, Any] = {}
        self.invocations = 0

    def with_structured_output(self, schema: Any, **options: Any) -> RunnableLambda[Any, Any]:
        self.options = options
        name = schema["name"] if isinstance(schema, dict) else schema.__name__
        output = self.replies.get(name, self.output)

        async def invoke(messages: list[Any]) -> dict[str, Any]:
            self.invocations += 1
            self.messages = self.sent[name] = messages
            if self.failures:
                raise self.failures.pop(0)
            if self.pause:
                await asyncio.Event().wait()
            try:
                parsed = (
                    json.loads(json.dumps(output))
                    if isinstance(schema, dict)
                    else schema.model_validate(output)
                )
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
        relations=policies.relations,
    )


ASSIGNMENTS: dict[str, Any] = {"assignments": []}


def assignments_call(meeting: MeetingInputDto) -> AssignmentInputDto:
    return select_assignment_windows(meeting, 3)


def links_call(meeting: MeetingInputDto) -> LinkInputDto:
    proposals = meeting.current_items[:3]
    references = tuple(p.reference for p in proposals)
    return LinkInputDto(meeting, LinkPurpose.REFINE, proposals, references, references)


async def test_구조화_출력_설정을_유지합니다(meeting: MeetingInputDto) -> None:
    model = Model(ASSIGNMENTS)
    await build(model).generate_assignments(assignments_call(meeting), Tsid(401))
    assert model.options == {"method": "json_schema", "include_raw": True}


async def test_스키마로_읽히지_않는_출력은_오류입니다(meeting: MeetingInputDto) -> None:
    with pytest.raises(ValueError):
        await build(Model({"scope": "회의"})).generate_assignments(
            assignments_call(meeting), Tsid(401)
        )


async def test_입력_예산_초과는_전체를_자르거나_모델을_부르지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(ASSIGNMENTS)
    with pytest.raises(MeetingInputTooLargeError):
        await build(model, max_input_characters=1).generate_assignments(
            assignments_call(meeting), Tsid(401)
        )
    assert model.messages == []


async def test_모델_대기는_호출_시간_한도에서_끝납니다(meeting: MeetingInputDto) -> None:
    spec = load_policies().meeting_analysis.assignments.model_copy(update={"timeout_seconds": 0.01})
    with pytest.raises(TimeoutError):
        await build(Model({}, pause=True), assignments=spec).generate_assignments(
            assignments_call(meeting), Tsid(401)
        )


def _retry() -> Any:
    return load_policies().meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )


async def test_일시적인_모델_실패는_YAML_예산_안에서_복구합니다(meeting: MeetingInputDto) -> None:
    model = Model(ASSIGNMENTS, failures=[TimeoutError(), TimeoutError()])
    result = await build(model, retry=_retry()).generate_assignments(
        assignments_call(meeting), Tsid(401)
    )
    assert (isinstance(result, AssignmentDraftsDto), model.invocations) == (
        True,
        _retry().max_attempts,
    )


async def test_알_수_없는_모델_실패는_재시도하지_않습니다(meeting: MeetingInputDto) -> None:
    model = Model(ASSIGNMENTS, failures=[RuntimeError("회의 원문")])
    with pytest.raises(RuntimeError):
        await build(model).generate_assignments(assignments_call(meeting), Tsid(401))
    assert model.invocations == 1


async def test_일시적인_모델_실패가_소진되면_마지막_오류를_돌려줍니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(ASSIGNMENTS, failures=[TimeoutError(), TimeoutError(), TimeoutError()])
    with pytest.raises(TimeoutError):
        await build(model, retry=_retry()).generate_assignments(
            assignments_call(meeting), Tsid(401)
        )
    assert model.invocations == _retry().max_attempts


async def test_구조화_출력_실패는_재시도하지_않습니다(meeting: MeetingInputDto) -> None:
    model = Model({})
    with pytest.raises(ValueError):
        await build(model).generate_assignments(assignments_call(meeting), Tsid(401))
    assert model.invocations == 1


async def test_관계_다듬기는_자식마다_부모를_번호_그대로_옮깁니다(meeting: MeetingInputDto) -> None:
    output = {
        "parents": [
            {
                "child": "P2",
                "parent": "P1",
                "kind": "IMPLEMENTS",
                "judgment": "PROPOSED",
                "reason": "결정의 실행입니다.",
                "citations": [1],
            }
        ],
        "challenges": [],
    }
    drafts = await build(Model(output)).link_relations(links_call(meeting), Tsid(401))
    assert [(d.child, d.parent, d.kind) for d in drafts.links] == [(2, 1, "IMPLEMENTS")]


async def test_관계_다듬기_입력은_관계_종류의_정의를_싣습니다(meeting: MeetingInputDto) -> None:
    model = Model({"parents": [], "challenges": []})
    await build(model).link_relations(links_call(meeting), Tsid(401))
    definition = load_policies().relations.rule("IMPLEMENTS").definition
    assert any(definition in str(message.content) for message in model.messages)


def test_출력_스키마는_중첩_필드도_누락과_추가를_허용하지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    schemas = [
        AssignmentOutput.model_json_schema(),
        link_output(links_call(meeting)).model_json_schema(),
    ]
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
