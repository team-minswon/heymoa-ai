import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from tests.paths import ROOT

from benchmarks.meeting.cases import read_meeting_input
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.refinement import LinkInputDto, LinkPurpose
from heymoa.application.dto.meeting_analysis.result import EvaluationAxis, EvaluationDraftsDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingInputTooLargeError,
)
from heymoa.application.services.meeting_analysis.references import resolve_label
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.outputs.meeting import EvaluationOutput
from heymoa.infrastructure.agent.analysis.relation_links import link_output
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting import render_meeting

SMOKE_DIR = ROOT / "tests/fixtures/meeting_analysis/smoke"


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
        decision=policies.live.judge.criteria[ProposalKind.DECISION],
    )


def rubric_on() -> MeetingAnalysisPolicy:
    policy = load_policies().meeting_analysis
    evaluation = policy.evaluation.model_copy(update={"fixed_rubric": True})
    return policy.model_copy(update={"evaluation": evaluation})


EVALUATION = {
    "observations": [],
    "scope": "회의",
    "criteria": "기준",
    "unavailable_reason": "근거 부족",
}


def links_call(meeting: MeetingInputDto) -> LinkInputDto:
    proposals = meeting.current_items[:3]
    references = tuple(p.reference for p in proposals)
    return LinkInputDto(meeting, LinkPurpose.REFINE, proposals, references, references)


async def test_평가_불가는_오류와_구분하고_구조화_출력_설정을_유지합니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(EVALUATION)
    result = await build(model).generate_evaluation(meeting, Tsid(401))
    assert (result.unavailable_reason, model.options) == (
        "근거 부족",
        {"method": "json_schema", "include_raw": True},
    )


async def test_스키마로_읽히지_않는_출력은_오류입니다(meeting: MeetingInputDto) -> None:
    with pytest.raises(ValueError):
        await build(Model({"scope": "회의"})).generate_evaluation(meeting, Tsid(401))


async def test_입력_예산_초과는_전체를_자르거나_모델을_부르지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(EVALUATION)
    with pytest.raises(MeetingInputTooLargeError):
        await build(model, max_input_characters=1).generate_evaluation(meeting, Tsid(401))
    assert model.messages == []


async def test_모델_대기는_호출_시간_한도에서_끝납니다(meeting: MeetingInputDto) -> None:
    spec = load_policies().meeting_analysis.evaluation.model_copy(update={"timeout_seconds": 0.01})
    with pytest.raises(TimeoutError):
        await build(Model({}, pause=True), evaluation=spec).generate_evaluation(meeting, Tsid(401))


def _retry() -> Any:
    return load_policies().meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )


async def test_일시적인_모델_실패는_YAML_예산_안에서_복구합니다(meeting: MeetingInputDto) -> None:
    model = Model(EVALUATION, failures=[TimeoutError(), TimeoutError()])
    result = await build(model, retry=_retry()).generate_evaluation(meeting, Tsid(401))
    assert (isinstance(result, EvaluationDraftsDto), model.invocations) == (
        True,
        _retry().max_attempts,
    )


async def test_알_수_없는_모델_실패는_재시도하지_않습니다(meeting: MeetingInputDto) -> None:
    model = Model(EVALUATION, failures=[RuntimeError("회의 원문")])
    with pytest.raises(RuntimeError):
        await build(model).generate_evaluation(meeting, Tsid(401))
    assert model.invocations == 1


async def test_일시적인_모델_실패가_소진되면_마지막_오류를_돌려줍니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(EVALUATION, failures=[TimeoutError(), TimeoutError(), TimeoutError()])
    with pytest.raises(TimeoutError):
        await build(model, retry=_retry()).generate_evaluation(meeting, Tsid(401))
    assert model.invocations == _retry().max_attempts


async def test_구조화_출력_실패는_재시도하지_않습니다(meeting: MeetingInputDto) -> None:
    model = Model({})
    with pytest.raises(ValueError):
        await build(model).generate_evaluation(meeting, Tsid(401))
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


def test_렌더는_종류별로_묶되_철회와_해결된_질문을_빼지_않습니다(meeting: MeetingInputDto) -> None:
    """종류 안에서는 원본 순서라 라벨이 1부터 오릅니다. 이력(철회·해결)도 그대로 실립니다."""
    rendered = json.loads(render_meeting(meeting))
    flat = [item for group in rendered["proposals"].values() for item in group]
    assert (
        [item["label"] for item in rendered["proposals"]["ACTION_ITEM"]],
        sorted(item["content"] for item in flat),
        [item["close_reason"] for item in rendered["proposals"]["DECISION"]],
        [item["text"] for item in rendered["utterances"]],
    ) == (
        ["T1", "T2", "T3"],
        sorted(item.content for item in meeting.proposals),
        [None, "RETRACTED"],
        [item.text for item in meeting.utterances],
    )


def test_출력_스키마는_중첩_필드도_누락과_추가를_허용하지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    schemas = [
        EvaluationOutput.model_json_schema(),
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


@pytest.mark.parametrize("path", sorted(SMOKE_DIR.glob("*.json")), ids=lambda path: path.stem)
def test_모델이_보는_라벨은_모두_그_명제로_되돌아갑니다(path: Path) -> None:
    """렌더가 매긴 라벨과 선별이 되돌리는 표가 같은 번호 체계입니다. 표 밖 번호는 렌더 탓이 아닙니다."""
    inputs = read_meeting_input(path)
    rendered = json.loads(render_meeting(inputs))["proposals"]
    shown = {item["label"]: item["content"] for group in rendered.values() for item in group}
    assert len(shown) == len(inputs.proposals)
    assert all(
        next(p.content for p in inputs.proposals if p.reference == resolve_label(inputs, label))
        == content
        for label, content in shown.items()
    )


async def test_고정_루브릭을_끄면_평가_지시와_입력이_바이트까지_예전과_같습니다(
    meeting: MeetingInputDto,
) -> None:
    """예전 순서는 지시가 앞이라 입력 앞 배치를 끄고 견줍니다."""
    policies = load_policies()
    model = Model(EVALUATION)
    evaluation = policies.meeting_analysis.evaluation.model_copy(update={"fixed_rubric": False})
    await build(model, evaluation=evaluation, shared_input_first=False).generate_evaluation(
        meeting, Tsid(401)
    )
    stable, per_run = assemble(
        policies.prompt_fallbacks[policies.meeting_analysis.evaluation.prompt],
        {"input": render_meeting(meeting)},
        trailing=HumanMessage,
    )
    expected = [message.content for message in (*stable, *per_run)]
    assert [message.content for message in model.messages] == expected


async def test_고정_루브릭을_켜면_축별_기준을_평가_지시에_싣습니다(
    meeting: MeetingInputDto,
) -> None:
    evaluation = rubric_on().evaluation
    model = Model(EVALUATION)
    await build(model, evaluation=evaluation).generate_evaluation(meeting, Tsid(401))
    sentence = evaluation.rubric.axes[EvaluationAxis.ACTION_SPECIFICITY].needs_fix
    assert any(sentence in message.content for message in model.messages)


async def test_고정_루브릭은_실시간_판정의_결정_정의를_함께_싣습니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(EVALUATION)
    await build(model, evaluation=rubric_on().evaluation).generate_evaluation(meeting, Tsid(401))
    holds = load_policies().live.judge.criteria[ProposalKind.DECISION].holds
    assert any(holds in message.content for message in model.messages)


def test_결정_정의_없이_고정_루브릭을_켜면_조립에서_거절합니다() -> None:
    policies = load_policies()
    with pytest.raises(ValueError, match="결정 정의"):
        LangChainMeetingGenerator(
            rubric_on(),
            Mock(spec=ModelRegistry),
            StaticPrompts(policies.prompt_fallbacks),
            relations=policies.relations,
        )
