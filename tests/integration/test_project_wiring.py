import json
from typing import Any

import httpx

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJob
from heymoa.infrastructure.container.lanes import build_analysis_running, build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import _FixedRegistry
from tests.factories.policies import POOL
from tests.integration import test_project_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

factory = storage.factory
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot
meeting = storage.meeting


async def test_실제_조립의_요약_모델_출력을_PG에_보관하고_같은_callback을_보냅니다(
    factory: Any,
    job: ProjectAnalysisJob,
) -> None:
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "합성 검증"})
    callbacks = []

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    policies = load_policies()
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
        service = build_project_analysis(
            policies,
            factory.kw["bind"],
            client,
            _FixedRegistry(model),
            StaticPrompts(policies.prompt_fallbacks),
            list,
            build_analysis_running(factory.kw["bind"], policies.database, capacity=POOL.capacity),
        )
        first = await service.execute(job.request)
        second = await service.execute(job.request)
    assert first == second and callbacks[0] == callbacks[1]
    body = json.loads(callbacks[0])
    assert (body["purpose"], body["outcome"], body["result"]["unavailableReason"]) == (
        "CONCEPT_SUMMARY",
        "SUCCEEDED",
        "합성 검증",
    )
