import asyncio
from unittest.mock import Mock

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.agenda_fixtures import (
    POLICY,
    Prior,
    Settler,
    decisions,
    kept,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.application.services.meeting_analysis.agenda.meeting_agendas import attempt_unit
from heymoa.infrastructure.agent.analysis.agenda_graph import LangGraphAgendaSummarizer
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies


async def test_중첩_호출도_한_자리로_실행하고_반환합니다() -> None:
    capacity = ModelCallCapacity(1)

    async def nested() -> int:
        async with capacity, capacity:
            return 42

    async with asyncio.timeout(1):
        first = await attempt_unit(nested, 0.1, capacity)
        second = await asyncio.create_task(attempt_unit(nested, 0.1, capacity))

    assert (first, second) == ((42, None), (42, None))


async def test_슬롯_대기는_요약_단위_기한을_소진하지_않습니다() -> None:
    capacity = ModelCallCapacity(1)
    policies = load_policies()
    settings = policies.agendas
    model = Model(
        {"title": "모델 제목", "agenda_summary": "핵심 요약입니다.", "proposals": ["P1"]},
        replies={"MeetingOverviewOutput": {"headline": "회의 제목", "summary": "회의 정리입니다."}},
    )
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    generator = LangChainMeetingGenerator(
        policies.meeting_analysis,
        registry,
        StaticPrompts(policies.prompt_fallbacks),
        call_limit=capacity,
    )
    settlement = MeetingAgendaSettlement(
        Prior(NoteAgendasDto(40, (kept(1, "저장된 제목", 1, 2, 3),))), Settler(), settings
    )
    graph = LangGraphAgendaSummarizer(
        generator,
        POLICY.model_copy(update={"unit_timeout_seconds": 0.02}),
        settlement,
        1,
        call_limit=capacity,
    )
    async with capacity:
        task = asyncio.create_task(graph.summarize_agendas(decisions(3), Tsid(9)))
        await asyncio.sleep(0.06)
    async with asyncio.timeout(1):
        summary = await task

    assert (summary.readings, summary.overview, summary.result.sections[0].summary) == (
        (None,),
        None,
        "핵심 요약입니다.",
    )


@pytest.mark.parametrize("queued", [False, True])
async def test_대기와_중첩_실행_중_취소가_다음_task의_자리를_남깁니다(queued: bool) -> None:
    capacity = ModelCallCapacity(1)
    entered = asyncio.Event()

    async def wait() -> None:
        async with capacity:
            entered.set()
            await asyncio.Event().wait()

    async with capacity:
        task = asyncio.create_task(attempt_unit(wait, 1, capacity))
        if queued:
            await asyncio.sleep(0)
            task.cancel()
    if not queued:
        await entered.wait()
        task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with asyncio.timeout(1):
        async with capacity:
            result = await attempt_unit(lambda: asyncio.sleep(0, result=42), 0.01)

    assert result == (42, None)
