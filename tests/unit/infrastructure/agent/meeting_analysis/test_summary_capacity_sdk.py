"""실제 SDK의 확정·해석·정리 호출과 그래프 단위 기한을 함께 검증합니다."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from functools import partial

import httpx
import pytest
from tests.unit.benchmarks.meeting.gateway import MeetingGateway
from tests.unit.infrastructure.agent.meeting_analysis.agenda_fixtures import (
    Prior,
    decisions,
    kept,
    meeting,
)

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases, to_summary_answer
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.analysis.agenda_graph import LangGraphAgendaSummarizer
from heymoa.infrastructure.agent.analysis.meeting import MeetingModels, build_meeting_models
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases


class Gateway(MeetingGateway):
    def __init__(self, capacity: ModelCallCapacity, before: str = "") -> None:
        super().__init__()
        self.capacity, self.before = capacity, before
        self.blocker: asyncio.Task[None] | None = None
        self.started = asyncio.Event()
        self.entered = asyncio.Event()

    async def hold(self) -> None:
        self.started.set()
        async with self.capacity:
            self.entered.set()
            await asyncio.sleep(2.2)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        schema = json.loads(request.content)["text"]["format"]["name"]
        if schema == self.before:
            self.blocker = asyncio.create_task(self.hold())
            await self.started.wait()
        return await super().handle_async_request(request)


@asynccontextmanager
async def sdk_summary(
    capacity: ModelCallCapacity,
    gateway: MeetingGateway,
    prior: NoteAgendasDto | None = None,
    *,
    fresh_until: int | None = None,
) -> AsyncIterator[tuple[LangGraphAgendaSummarizer, MeetingModels]]:
    policies = load_policies()
    agendas = policies.agendas.model_copy(update={"handoff_wait_seconds": 0})
    if fresh_until is not None:
        agendas = agendas.model_copy(update={"fresh_until_proposals": fresh_until})
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        prompts = StaticPrompts(policies.prompt_fallbacks)
        for call in (
            agendas.final,
            policies.meeting_analysis.agenda_prose,
            policies.meeting_analysis.meeting_overview,
        ):
            models.chat_model(call, max_retries=0)
        generator = build_meeting_models(
            policies.meeting_analysis,
            models,
            prompts,
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
            call_limit=capacity,
        )
        settler = LangChainAgendaSettler(
            agendas.final,
            agendas,
            models,
            prompts,
            SettlePhrases.from_phrases(policies.phrases),
            call_site="agenda-final",
            call_limit=capacity,
            answer_reader=partial(to_summary_answer, language=policies.language),
        )
        settlement = MeetingAgendaSettlement(
            Prior(prior or NoteAgendasDto(None, ())), settler, agendas
        )
        graph = LangGraphAgendaSummarizer(
            generator.prose,
            policies.meeting_analysis.agenda_summary.model_copy(update={"unit_timeout_seconds": 1}),
            settlement,
            1,
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
            call_limit=capacity,
        )
        yield graph, generator


@pytest.mark.parametrize("stage", ["settle", "prose", "overview"])
async def test_실제_SDK의_각_요약_단계는_슬롯_대기로_단위_기한을_잃지_않습니다(stage: str) -> None:
    capacity = ModelCallCapacity(1)
    before = {"settle": "", "prose": "SettleOutput", "overview": "AgendaProseOutput"}[stage]
    gateway = Gateway(capacity, before)
    async with sdk_summary(capacity, gateway) as (graph, _):
        if stage == "settle":
            gateway.blocker = asyncio.create_task(gateway.hold())
            await gateway.entered.wait()
        try:
            async with asyncio.timeout(6):
                summary = await graph.summarize_agendas(decisions(3), Tsid(9))
            assert (
                summary.segmentation,
                summary.readings,
                summary.overview,
                summary.result.abstract,
                summary.result.sections[0].summary,
                gateway.formats,
            ) == (
                None,
                (None,),
                None,
                "배포 준비에 필요한 일정과 할 일을 정했습니다.",
                "배포 일정과 준비할 일을 확인했습니다.",
                ["SettleOutput", "AgendaProseOutput", "MeetingOverviewOutput"],
            )
        finally:
            if gateway.blocker is not None:
                gateway.blocker.cancel()
                with suppress(asyncio.CancelledError):
                    await gateway.blocker


async def test_이미_확정된_안건은_모델_슬롯이_차도_확정_결과를_바로_읽습니다() -> None:
    capacity = ModelCallCapacity(1)
    gateway = MeetingGateway()
    prior = NoteAgendasDto(40, (kept(1, "[긴급] Sprint Planning", 1, 2, 3),))
    async with sdk_summary(capacity, gateway, prior) as (graph, _):
        async with capacity:
            async with asyncio.timeout(0.25):
                result = await asyncio.create_task(graph.settle_agendas(decisions(3), Tsid(9)))

    assert (
        result.as_of,
        [(s.agenda_id, s.title) for s in result.agendas.segments],
        gateway.calls,
    ) == (
        40,
        [(Tsid(501), "[긴급] Sprint Planning")],
        0,
    )


@pytest.mark.parametrize("title", ["[긴급] 명제 묶음 검토", "Sprint Planning", "D1 출시"])
async def test_명제_없는_저장_안건은_슬롯_대기_없이_원문과_id를_보존합니다(title: str) -> None:
    capacity = ModelCallCapacity(1)
    gateway = MeetingGateway()
    saved = replace(kept(1, title), completed=True)
    async with sdk_summary(capacity, gateway, NoteAgendasDto(40, (saved,))) as (graph, _):
        async with capacity:
            async with asyncio.timeout(0.25):
                summary = await asyncio.create_task(graph.summarize_agendas(meeting(), Tsid(9)))

    assert (
        [(s.agenda_id, s.title, s.completed, s.members) for s in summary.result.sections],
        gateway.calls,
    ) == (
        [(Tsid(501), title, True, ())],
        0,
    )


async def test_새로_생성한_확정_제목은_저장된_제목과_달리_모델_표식을_거릅니다() -> None:
    class TaintedTitleGateway(MeetingGateway):
        def _reply(self, schema: str) -> object:
            reply = super()._reply(schema)
            if schema == "SettleOutput" and isinstance(reply, dict):
                return {
                    **reply,
                    "agendas": [{"id": 1, "title": "[MODEL] D1 배포 준비", "status": "OPEN"}],
                }
            return reply

    capacity = ModelCallCapacity(1)
    async with sdk_summary(capacity, TaintedTitleGateway()) as (graph, _):
        summary = await graph.summarize_agendas(decisions(3), Tsid(9))

    assert summary.result.sections[0].title == "배포 준비"


# 실패 호출의 계측과 그 뒤의 대체 결과를 같은 실행에서 대조합니다.
async def test_새_영어_제목을_전부_거른_확정은_안건_없음_성공으로_숨기지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class EnglishTitleGateway(MeetingGateway):
        def _reply(self, schema: str) -> object:
            reply = super()._reply(schema)
            if schema == "SettleOutput" and isinstance(reply, dict):
                return {
                    **reply,
                    "agendas": [{"id": 1, "title": "Sprint Planning", "status": "OPEN"}],
                }
            return reply

    gateway = EnglishTitleGateway()
    with caplog.at_level(logging.INFO):
        async with sdk_summary(ModelCallCapacity(1), gateway) as (graph, _):
            summary = await graph.summarize_agendas(decisions(3), Tsid(9))
    measured = [
        dict(part.split("=", 1) for part in record.getMessage().split() if "=" in part)
        for record in caplog.records
        if "feature=agenda_settle " in record.getMessage()
    ]

    assert (
        summary.segmentation,
        len(summary.result.sections),
        gateway.formats,
        [(row["outcome"], row["output_tokens"]) for row in measured],
    ) == (
        UnitFailure.INVALID_OUTPUT,
        1,
        [
            "SettleOutput",
            "SettleOutput",
            "SettleOutput",
            "AgendaProseOutput",
            "MeetingOverviewOutput",
        ],
        [("error", "20"), ("error", "20"), ("error", "20")],
    )


async def test_재확정에서_번호가_바뀌어도_저장된_영어_제목과_id를_보존합니다() -> None:
    class EchoTitleGateway(MeetingGateway):
        def _reply(self, schema: str) -> object:
            reply = super()._reply(schema)
            if schema == "SettleOutput":
                return {
                    "agendas": [{"id": 7, "title": "Sprint Planning", "status": "OPEN"}],
                    "members": [{"p": f"P{n}", "agenda": 7} for n in range(1, 4)],
                }
            return reply

    title = "  Sprint   Planning  "
    gateway = EchoTitleGateway()
    prior = NoteAgendasDto(0, (kept(1, title, 1),))
    async with sdk_summary(ModelCallCapacity(1), gateway, prior, fresh_until=3) as (graph, _):
        summary = await graph.summarize_agendas(decisions(3), Tsid(9))

    assert (
        summary.segmentation,
        [(section.agenda_id, section.title) for section in summary.result.sections],
        gateway.calls,
    ) == (None, [(Tsid(501), title)], 3)


async def test_최종_확정_제목의_거르기_실패_뒤_정상_답으로_복구합니다() -> None:
    class RecoveringGateway(MeetingGateway):
        def _reply(self, schema: str) -> object:
            reply = super()._reply(schema)
            if schema == "SettleOutput" and self.calls == 1 and isinstance(reply, dict):
                return {
                    **reply,
                    "agendas": [{"id": 1, "title": "Sprint Planning", "status": "OPEN"}],
                }
            return reply

    gateway = RecoveringGateway()
    async with sdk_summary(ModelCallCapacity(1), gateway) as (graph, _):
        summary = await graph.summarize_agendas(decisions(3), Tsid(9))

    assert (summary.segmentation, summary.result.sections[0].title, gateway.formats) == (
        None,
        "배포 준비",
        ["SettleOutput", "SettleOutput", "AgendaProseOutput", "MeetingOverviewOutput"],
    )
