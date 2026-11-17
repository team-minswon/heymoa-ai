"""실제 모델 호출에서 부모·자식 task의 슬롯 소유권과 취소 반환을 확인합니다."""

import asyncio
from contextlib import suppress
from dataclasses import replace

import httpx
import pytest
from tests.unit.application.meeting_analysis.test_generation import Generator, _generation
from tests.unit.application.meeting_analysis.test_generation import job as job
from tests.unit.benchmarks.meeting.gateway import MeetingGateway
from tests.unit.infrastructure.agent.meeting_analysis.test_summary_capacity_sdk import sdk_summary

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.prose import (
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.agenda.meeting_agendas import attempt_unit
from heymoa.application.services.meeting_analysis.meeting_generation_service import AgendaRoute
from heymoa.infrastructure.llm.capacity import ModelCallCapacity


async def test_자식_task는_부모의_모델_슬롯을_공유하거나_취소로_반환하지_않습니다() -> None:
    capacity = ModelCallCapacity(1)
    gateway = MeetingGateway()
    inputs = MeetingOverviewInputDto(())
    async with sdk_summary(capacity, gateway) as (_, generator):
        children: list[asyncio.Task[MeetingOverviewDraftDto]] = []
        try:
            async with capacity:
                first = asyncio.create_task(generator.prose.write_overview(inputs, Tsid(1)))
                children.append(first)
                await asyncio.sleep(0.05)
                before_cancel = gateway.calls
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
                second = asyncio.create_task(generator.prose.write_overview(inputs, Tsid(2)))
                children.append(second)
                await asyncio.sleep(0.05)
                after_cancel = gateway.calls
                await generator.prose.write_overview(inputs, Tsid(3))
                while_owned = gateway.calls
            async with asyncio.timeout(2):
                await second
        finally:
            for child in children:
                child.cancel()
            for child in children:
                with suppress(asyncio.CancelledError):
                    await child

    assert (before_cancel, after_cancel, while_owned, gateway.calls) == (0, 0, 1, 2)


class BlockingGateway(MeetingGateway):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.attempts = self.active = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.attempts += 1
        if self.attempts == 1:
            self.active += 1
            self.started.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.active -= 1
        return await super().handle_async_request(request)


async def test_SDK_요청_실행_중_취소도_중첩_슬롯을_반환하고_다음_요청을_허용합니다() -> None:
    capacity = ModelCallCapacity(1)
    gateway = BlockingGateway()
    inputs = MeetingOverviewInputDto(())
    async with sdk_summary(capacity, gateway) as (_, generator):

        async def call() -> MeetingOverviewDraftDto:
            return await generator.prose.write_overview(inputs, Tsid(9))

        task = asyncio.create_task(attempt_unit(call, 2, capacity))
        try:
            async with asyncio.timeout(3):
                await gateway.started.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                result, failure = await attempt_unit(call, 2, capacity)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    assert (result, failure, gateway.attempts, gateway.active) == (
        MeetingOverviewDraftDto(
            "배포 준비 일정 확정", "배포 준비에 필요한 일정과 할 일을 정했습니다."
        ),
        None,
        2,
        0,
    )


async def test_전체_실행_기한은_모델_슬롯_대기도_포함합니다(job: MeetingAnalysisJobDto) -> None:
    capacity = ModelCallCapacity(1)
    gateway = MeetingGateway()
    request = replace(job, requested=frozenset({AnalysisRegion.SUMMARY}))
    async with sdk_summary(capacity, gateway) as (graph, _):
        flow = _generation(
            Generator(),
            run_timeout_seconds=0.05,
            agendas=AgendaRoute(graph, lambda _run, _summary: None),
        )

        async def generate() -> list[tuple[AnalysisRegion, object]]:
            return [item async for item in flow.generate(request)]

        async with capacity:
            async with asyncio.timeout(0.5):
                outcomes = await asyncio.create_task(generate())

    assert (outcomes, gateway.calls) == (
        [
            (
                AnalysisRegion.SUMMARY,
                RegionFailureDto("GENERATION_TIMEOUT", "회의 분석 전체 제한 시간을 넘었습니다."),
            )
        ],
        0,
    )
