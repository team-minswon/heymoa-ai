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
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationAxis,
    EvaluationDrafts,
    RelationDrafts,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingInputTooLargeError,
)
from heymoa.application.services.meeting_references import resolve_label, screen_relations
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.outputs.meeting import EvaluationOutput, RelationOutput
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
        decision=policies.live.judge.criteria[ProposalKind.DECISION],
    )


def rubric_on() -> MeetingAnalysisPolicy:
    policy = load_policies().meeting_analysis
    evaluation = policy.evaluation.model_copy(update={"fixed_rubric": True})
    return policy.model_copy(update={"evaluation": evaluation})


EMPTY_GROUPS: dict[str, list[Any]] = {
    "executes": [],
    "background": [],
    "resolves": [],
    "explains": [],
    "responds_to": [],
    "belongs_to": [],
    "reports_progress": [],
    "supports_decision": [],
}


def relations(**groups: list[dict[str, Any]]) -> dict[str, Any]:
    """종류별 목록 출력입니다. 안 준 종류는 빈 목록입니다."""
    return {"contexts": [], **EMPTY_GROUPS, **groups}


def link(**fields: Any) -> dict[str, Any]:
    """결정 D1 → 할 일 T1 의 executes 항목입니다."""
    return {
        "decision": "D1",
        "action_item": "T1",
        "judgment": "PROPOSED",
        "reason": "결정의 실행 항목입니다.",
        "citations": [1],
        **fields,
    }


async def test_정상_빈_관계와_구조화_출력_설정을_유지합니다(meeting: MeetingInput) -> None:
    model = Model(relations())
    result = await build(model).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))
    assert (result, model.options) == (
        RelationDrafts((), ()),
        {"method": "json_schema", "include_raw": True},
    )


@pytest.mark.parametrize("change", ["missing", "wrong_number"])
async def test_스키마로_읽히지_않는_출력은_정상_관계_없음으로_바뀌지_않습니다(
    meeting: MeetingInput, change: str
) -> None:
    """표 밖 번호·근거 없음은 초안까지는 옵니다(선별이 관계 단위로 버립니다). 여기서는 스키마
    위반만 봅니다 — 종류별 목록 누락과 라벨 자리의 맨 번호."""
    item = link()
    if change == "wrong_number":
        item["decision"] = 1
    output = relations(executes=[item])
    if change == "missing":
        del output["executes"]
    with pytest.raises(ValueError):
        await build(Model(output)).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))


async def test_입력_예산_초과는_전체를_자르거나_모델을_부르지_않습니다(
    meeting: MeetingInput,
) -> None:
    model = Model(relations())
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


async def test_일시적인_모델_실패는_YAML_예산_안에서_복구합니다(
    meeting: MeetingInput,
) -> None:
    model = Model(relations(), failures=[TimeoutError(), TimeoutError()])
    retry = load_policies().meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )

    result = await build(model, retry=retry).generate_region(
        meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )

    assert result == RelationDrafts((), ())
    assert model.invocations == retry.max_attempts


async def test_알_수_없는_모델_실패는_재시도하지_않습니다(meeting: MeetingInput) -> None:
    model = Model(relations(), failures=[RuntimeError("회의 원문")])

    with pytest.raises(RuntimeError):
        await build(model).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))

    assert model.invocations == 1


async def test_일시적인_모델_실패가_소진되면_마지막_오류를_돌려줍니다(
    meeting: MeetingInput,
) -> None:
    model = Model(relations(), failures=[TimeoutError(), TimeoutError(), TimeoutError()])
    retry = load_policies().meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )

    with pytest.raises(TimeoutError):
        await build(model, retry=retry).generate_region(
            meeting, AnalysisRegion.RELATIONS, Tsid(401)
        )

    assert model.invocations == retry.max_attempts


async def test_구조화_출력_실패는_재시도하지_않습니다(meeting: MeetingInput) -> None:
    model = Model({})

    with pytest.raises(ValueError):
        await build(model).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))

    assert model.invocations == 1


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
    assert isinstance(result, EvaluationDrafts) and result.unavailable_reason == "근거 부족"


def test_렌더는_종류별로_묶되_철회와_해결된_질문을_빼지_않습니다(meeting: MeetingInput) -> None:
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


async def test_명제_라벨과_전사_번호를_실제_원본_참조로_되돌립니다(meeting: MeetingInput) -> None:
    drafts = await build(Model(relations(executes=[link()]))).generate_region(
        meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(drafts, RelationDrafts)
    result = screen_relations(meeting, drafts).result
    assert (
        result.relations[0].source,
        result.relations[0].target,
        result.relations[0].citations,
    ) == (
        meeting.proposals[1].reference,
        meeting.proposals[2].reference,
        (meeting.utterances[0].id,),
    )


@pytest.mark.parametrize(
    "group,slots,kind,source,target",
    [
        ("belongs_to", {"member": "D1", "agenda": "A1", "citations": [1, 5]}, "BELONGS_TO", 2, 8),
        ("belongs_to", {"member": "Q1", "agenda": "A1", "citations": [3, 5]}, "BELONGS_TO", 6, 8),
        (
            "reports_progress",
            {"status_report": "S1", "target": "T1", "citations": [6]},
            "REPORTS_PROGRESS",
            9,
            3,
        ),
        (
            "supports_decision",
            {"insight": "N1", "decision": "D1", "citations": [7]},
            "SUPPORTS_DECISION",
            10,
            2,
        ),
    ],
)
async def test_추가_관계를_생성해도_원본_종류와_상태는_유지합니다(
    structured_meeting: MeetingInput,
    group: str,
    slots: dict[str, Any],
    kind: str,
    source: int,
    target: int,
) -> None:
    """종류별 칸이 끝점의 종류와 방향을 정합니다. 라벨 D1·Q1·T1 은 종류별 번호라 전역 번호와 다릅니다."""
    before = structured_meeting.proposals
    item = {"judgment": "PROPOSED", "reason": "관계 이유입니다.", **slots}
    drafts = await build(Model(relations(**{group: [item]}))).generate_region(
        structured_meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(drafts, RelationDrafts)
    result = screen_relations(structured_meeting, drafts).result
    assert (
        result.relations[0].source,
        result.relations[0].target,
        result.relations[0].kind.value,
        structured_meeting.proposals,
    ) == (before[source - 1].reference, before[target - 1].reference, kind, before)


async def test_한_종류_칸에_다른_종류의_라벨이_오면_그_관계만_종류_사유로_버립니다(
    meeting: MeetingInput,
) -> None:
    """모든 끝점이 라벨이라 칸을 뒤바꿔 채운 것이 표 밖 번호가 아니라 종류 어긋남으로 드러납니다."""
    drafts = await build(
        Model(relations(executes=[link(decision="T1", action_item="D1")]))
    ).generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))
    assert isinstance(drafts, RelationDrafts)
    screening = screen_relations(meeting, drafts)
    assert (screening.result.relations, [item.reason for item in screening.dropped]) == (
        (),
        ["ACTION_ITEM→DECISION 는 정의가 허용하지 않는 종류입니다"],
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


EVALUATION = {
    "observations": [],
    "scope": "회의",
    "criteria": "기준",
    "unavailable_reason": "근거 부족",
}


@pytest.mark.parametrize("first", [True, False])
async def test_입력을_앞에_두면_관계와_평가의_첫_메시지가_바이트까지_같습니다(
    meeting: MeetingInput, first: bool
) -> None:
    """같은 회의 입력을 나누는 두 영역이 앞부분 캐시를 나눕니다. 끄면 영역마다 다른 지시가 앞에 섭니다."""
    model = Model(relations(), replies={"EvaluationOutput": EVALUATION})
    generator = build(model, shared_input_first=first)
    await generator.generate_region(meeting, AnalysisRegion.RELATIONS, Tsid(401))
    await generator.generate_region(meeting, AnalysisRegion.EVALUATION, Tsid(401))
    heads = [model.sent[name][0].content for name in ("RelationOutput", "EvaluationOutput")]
    assert (heads[0] == heads[1], heads[0] == render_meeting(meeting)) == (first, first)


async def test_고정_루브릭을_끄면_평가_지시와_입력이_바이트까지_예전과_같습니다(
    meeting: MeetingInput,
) -> None:
    """예전 순서는 지시가 앞이라 입력 앞 배치를 끄고 견줍니다."""
    policies = load_policies()
    model = Model(EVALUATION)
    evaluation = policies.meeting_analysis.evaluation.model_copy(update={"fixed_rubric": False})
    await build(model, evaluation=evaluation, shared_input_first=False).generate_region(
        meeting, AnalysisRegion.EVALUATION, Tsid(401)
    )
    stable, per_run = assemble(
        policies.prompt_fallbacks[policies.meeting_analysis.evaluation.prompt],
        {"input": render_meeting(meeting)},
        trailing=HumanMessage,
    )
    expected = [message.content for message in (*stable, *per_run)]
    assert [message.content for message in model.messages] == expected


async def test_고정_루브릭을_켜면_축별_기준을_평가_지시에_싣습니다(meeting: MeetingInput) -> None:
    evaluation = rubric_on().evaluation
    model = Model(EVALUATION)
    await build(model, evaluation=evaluation).generate_region(
        meeting, AnalysisRegion.EVALUATION, Tsid(401)
    )
    sentence = evaluation.rubric.axes[EvaluationAxis.ACTION_SPECIFICITY].needs_fix
    assert any(sentence in message.content for message in model.messages)


async def test_고정_루브릭은_실시간_판정의_결정_정의를_함께_싣습니다(meeting: MeetingInput) -> None:
    model = Model(EVALUATION)
    await build(model, evaluation=rubric_on().evaluation).generate_region(
        meeting, AnalysisRegion.EVALUATION, Tsid(401)
    )
    holds = load_policies().live.judge.criteria[ProposalKind.DECISION].holds
    assert any(holds in message.content for message in model.messages)


async def test_고정_루브릭은_관계_지시에는_붙지_않습니다(meeting: MeetingInput) -> None:
    model = Model(relations())
    await build(model, evaluation=rubric_on().evaluation).generate_region(
        meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert load_policies().meeting_analysis.evaluation.rubric.version not in str(model.messages)


def test_결정_정의_없이_고정_루브릭을_켜면_조립에서_거절합니다() -> None:
    policies = load_policies()
    with pytest.raises(ValueError, match="결정 정의"):
        LangChainMeetingGenerator(
            rubric_on(),
            Mock(spec=ModelRegistry),
            StaticPrompts(policies.prompt_fallbacks),
        )
