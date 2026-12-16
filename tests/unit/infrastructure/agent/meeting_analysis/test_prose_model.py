from typing import Any

import httpx
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import RunnableLambda
from tests.unit.benchmarks.gateway import StructuredGateway
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
    OverviewAgendaDto,
    OverviewProposalDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import (
    SummaryPhrases,
    render_agenda_prose,
    render_meeting_overview,
)

_KOREAN = SummaryPhrases.from_phrases(load_policies().phrases, Language.KO)


def test_안건_핵심의_번호를_옮기고_제목과_요약을_거릅니다() -> None:
    output = prose_output(2).model_validate(
        {
            "title": "[AGENDA] 캐시 도입",
            "agenda_summary": "P1 캐시를 도입합니다. Let me think. {broken",
            "proposals": ["P2", "P1", "P2"],
        }
    )

    assert output.to_draft(Language.KO) == AgendaProseDraftDto(
        "캐시 도입", "캐시를 도입합니다.", (2, 1)
    )


def test_헤드라인과_정리를_거른_뒤_안쪽_이름으로_옮깁니다() -> None:
    output = MeetingOverviewOutput.model_validate(
        {"headline": "T1 캐시 도입", "summary": "[OVERVIEW] 캐시를 도입합니다. }[/OVERVIEW]"}
    )

    assert output.to_draft(Language.KO) == MeetingOverviewDraftDto(
        "캐시 도입", "캐시를 도입합니다."
    )


@pytest.mark.parametrize("field", ["title", "agenda_summary", "headline", "summary"])
def test_거른_뒤_비는_요약_출력은_거절합니다(field: str) -> None:
    values = (
        {"title": "캐시", "agenda_summary": "캐시를 도입합니다.", "proposals": ["P1"]}
        if field in {"title", "agenda_summary"}
        else {"headline": "캐시", "summary": "캐시를 도입합니다."}
    )
    values[field] = "Let me think."
    schema = prose_output(1) if "title" in values else MeetingOverviewOutput

    with pytest.raises(ValueError, match="거른 뒤"):
        schema.model_validate(values).to_draft(Language.KO)


@pytest.mark.parametrize("proposals", [["P99"], []])
def test_안건_해석은_입력의_근거를_하나_이상_가리켜야_합니다(proposals: Any) -> None:
    with pytest.raises(ValueError):
        prose_output(2).model_validate(
            {"title": "캐시", "agenda_summary": "캐시를 도입합니다.", "proposals": proposals}
        )


def test_안건_해석은_소속_명제와_인용한_발화만_읽습니다(meeting: MeetingInputDto) -> None:
    inputs = AgendaReadingInputDto(meeting, meeting.current_items[:2])
    rendered = render_agenda_prose(inputs, _KOREAN)
    cited = {
        citation.segment_id for proposal in inputs.proposals for citation in proposal.citations
    }

    assert (
        all(item.text in rendered for item in meeting.utterances if item.id in cited),
        any(item.text in rendered for item in meeting.utterances if item.id not in cited),
        "P3" in rendered,
        "근거 발화" in rendered,
    ) == (True, False, False, True)


def test_정리는_안건_요약과_안건별_결정_질문을_읽습니다() -> None:
    inputs = MeetingOverviewInputDto(
        (
            OverviewAgendaDto(
                2,
                "조회 성능",
                "캐시를 도입합니다.",
                (OverviewProposalDto(ProposalKind.ACTION_ITEM, "다음 주 배포"),),
                (OverviewProposalDto(ProposalKind.QUESTION, "용량 상한"),),
            ),
        )
    )

    assert render_meeting_overview(inputs, _KOREAN) == (
        "[안건]\nT2 조회 성능\n캐시를 도입합니다.\n"
        "[결정·할 일]\nT2 (ACTION_ITEM) 다음 주 배포\n[열린 질문·이슈]\nT2 (QUESTION) 용량 상한"
    )


async def test_새_안건_해석_호출에_출력_거르기를_연결합니다(meeting: MeetingInputDto) -> None:
    model = Model(
        {
            "title": "P1 캐시",
            "agenda_summary": "캐시를 도입합니다. Let me think.",
            "proposals": ["P1"],
        }
    )
    result = await build(model).prose.read_prose(
        AgendaReadingInputDto(meeting, meeting.current_items), Tsid(9)
    )

    assert result == AgendaProseDraftDto("캐시", "캐시를 도입합니다.", (1,))


async def test_새_회의_정리_호출에_출력_거르기를_연결합니다() -> None:
    model = Model({"headline": "T1 캐시", "summary": "캐시를 도입합니다. Let me think."})
    inputs = MeetingOverviewInputDto((OverviewAgendaDto(1, "캐시", "캐시 도입", (), ()),))
    result = await build(model).prose.write_overview(inputs, Tsid(9))

    assert result == MeetingOverviewDraftDto("캐시", "캐시를 도입합니다.")


class NestedCalls(BaseCallbackHandler):
    def __init__(self) -> None:
        self.names: list[str | None] = []

    def on_chain_start(self, serialized: Any, inputs: Any, **kwargs: Any) -> None:
        if kwargs.get("parent_run_id") is not None:
            self.names.append(kwargs.get("name"))


async def test_새_요약_호출은_노드의_trace_아래로_이어집니다(meeting: MeetingInputDto) -> None:
    generator = build(Model({"title": "캐시", "agenda_summary": "캐시 도입", "proposals": ["P1"]}))
    calls = NestedCalls()

    async def node(_: object) -> None:
        await generator.prose.read_prose(
            AgendaReadingInputDto(meeting, meeting.current_items), Tsid(9)
        )

    await RunnableLambda(node).ainvoke(None, {"callbacks": [calls]})

    assert "generate-meeting-agenda_prose" in calls.names


class ProseGateway(StructuredGateway):
    """HTTP 호출마다 다음 본문을 내고 마지막 본문은 반복합니다."""

    def __init__(self, *summaries: str) -> None:
        super().__init__()
        self.summaries = summaries

    def _reply(self, schema: str) -> object:
        summary = self.summaries[min(self.calls - 1, len(self.summaries) - 1)]
        if schema == "MeetingOverviewOutput":
            return {"headline": "캐시", "summary": summary}
        return {"title": "캐시", "agenda_summary": summary, "proposals": ["P1"]}


async def _prose_from_sdk(
    gateway: ProseGateway, call: str, meeting: MeetingInputDto
) -> AgendaProseDraftDto | MeetingOverviewDraftDto:
    policies = load_policies()
    retry = policies.meeting_analysis.retry.model_copy(
        update={"max_attempts": 2, "initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        generator = build_meeting_models(
            policies.meeting_analysis.model_copy(update={"retry": retry}),
            models,
            StaticPrompts(policies.prompt_fallbacks),
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
        )
        if call == "agenda":
            return await generator.prose.read_prose(
                AgendaReadingInputDto(meeting, meeting.current_items), Tsid(404)
            )
        return await generator.prose.write_overview(MeetingOverviewInputDto(()), Tsid(404))


@pytest.mark.parametrize("call", ["agenda", "overview"])
async def test_SDK_요약의_문장_뒤_홀로_남은_구두점은_제거합니다(
    meeting: MeetingInputDto, call: str
) -> None:
    gateway = ProseGateway("캐시를 도입합니다. /")
    result = await _prose_from_sdk(gateway, call, meeting)
    expected = (
        AgendaProseDraftDto("캐시", "캐시를 도입합니다.", (1,))
        if call == "agenda"
        else MeetingOverviewDraftDto("캐시", "캐시를 도입합니다.")
    )
    assert (result, gateway.calls) == (expected, 1)


@pytest.mark.parametrize("call", ["agenda", "overview"])
async def test_SDK_구두점뿐인_요약은_거절하고_다음_본문으로_복구합니다(
    meeting: MeetingInputDto, call: str
) -> None:
    gateway = ProseGateway(" / ", "캐시를 도입합니다.")
    result = await _prose_from_sdk(gateway, call, meeting)
    expected = (
        AgendaProseDraftDto("캐시", "캐시를 도입합니다.", (1,))
        if call == "agenda"
        else MeetingOverviewDraftDto("캐시", "캐시를 도입합니다.")
    )
    assert (result, gateway.calls) == (expected, 2)


@pytest.mark.parametrize("call", ["agenda", "overview"])
async def test_SDK_구두점뿐인_요약이_계속되면_예산_뒤_실패합니다(
    meeting: MeetingInputDto, call: str
) -> None:
    gateway = ProseGateway(" / ")
    with pytest.raises(OutputParserException):
        await _prose_from_sdk(gateway, call, meeting)
    assert gateway.calls == 2
