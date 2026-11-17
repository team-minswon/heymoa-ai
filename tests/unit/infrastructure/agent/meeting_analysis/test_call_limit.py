import asyncio
from typing import Any
from unittest.mock import Mock

from langchain_core.runnables import RunnableLambda
from tests.unit.infrastructure.agent.agendas.test_settler import REQUEST, SETTLED
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import (
    ASSIGNMENTS,
    Model,
    assignments_call,
)

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.analysis.meeting import MeetingModels, build_meeting_models
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases


class BlockingModel(Model):
    def __init__(self) -> None:
        super().__init__(ASSIGNMENTS, replies={"SettleOutput": SETTLED})
        self.active = self.peak = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    def with_structured_output(self, schema: Any, **options: Any) -> RunnableLambda[Any, Any]:
        inner = super().with_structured_output(schema, **options)

        async def invoke(messages: Any) -> Any:
            self.active += 1
            self.peak = max(self.peak, self.active)
            if self.active >= 2:
                self.started.set()
            try:
                await self.release.wait()
                return await inner.ainvoke(messages)
            finally:
                self.active -= 1

        return RunnableLambda(invoke)


def _calls(model: Model) -> tuple[MeetingModels, LangChainAgendaSettler]:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    prompts = StaticPrompts(policies.prompt_fallbacks)
    limit = ModelCallCapacity(2)
    return (
        build_meeting_models(
            policies.meeting_analysis,
            registry,
            prompts,
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
            call_limit=limit,
        ),
        LangChainAgendaSettler(
            policies.agendas.final,
            policies.agendas,
            registry,
            prompts,
            SettlePhrases.from_phrases(policies.phrases),
            call_site="agenda-final",
            call_limit=limit,
        ),
    )


async def test_확정과_다른_그래프의_모델_호출이_같은_상한을_사용합니다(
    meeting: MeetingInputDto,
) -> None:
    model = BlockingModel()
    generator, settler = _calls(model)
    tasks: list[asyncio.Task[Any]] = [
        asyncio.create_task(
            generator.assignments.generate_assignments(assignments_call(meeting), Tsid(i))
        )
        for i in range(6)
    ]
    tasks.append(asyncio.create_task(settler.settle_agendas(REQUEST, "settle")))
    try:
        async with asyncio.timeout(2):
            await model.started.wait()
            await asyncio.sleep(0.01)
            model.release.set()
            for task in tasks:
                await task
    finally:
        for task in tasks:
            task.cancel()
    assert (model.peak, model.invocations) == (2, 7)


async def test_호출_취소가_뒤_그래프의_모델_실행_예산을_돌려줍니다(
    meeting: MeetingInputDto,
) -> None:
    model = BlockingModel()
    generator, settler = _calls(model)
    tasks = [
        asyncio.create_task(
            generator.assignments.generate_assignments(assignments_call(meeting), Tsid(i))
        )
        for i in range(2)
    ]
    async with asyncio.timeout(2):
        await model.started.wait()
        tasks[0].cancel()
        try:
            await tasks[0]
        except asyncio.CancelledError:
            pass
        model.release.set()
        await tasks[1]
        answer = await settler.settle_agendas(REQUEST, "settle")
    assert answer is not None and model.active == 0
