import json
from datetime import UTC, datetime
from typing import Any

import httpx

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJobDto
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.analysis_lanes import build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import _FixedRegistry
from tests.doubles.database import registry_for
from tests.integration import test_project_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

factory = storage.factory
database = storage.database
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot
REQUESTED_AT = datetime(2026, 10, 1, 10, tzinfo=UTC)


async def test_실제_조립의_요약_모델_출력을_PG에_보관하고_같은_callback을_보냅니다(
    database: TransactionRunner,
    factory: Any,
    job: ProjectAnalysisJobDto,
) -> None:
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "합성 검증"})
    callbacks = []

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    policies = load_policies()
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
        service = build_project_analysis(
            RuntimeSettings(),
            policies,
            registry_for(database, None),
            client,
            _FixedRegistry(model),
            StaticPrompts(policies.prompt_fallbacks),
            list,
        )
        assert await service.execute_queued(job.request, REQUESTED_AT)
        assert await service.execute_queued(job.request, REQUESTED_AT)
    assert callbacks[0] == callbacks[1]
    body = json.loads(callbacks[0])
    assert (body["purpose"], body["outcome"], body["result"]["unavailableReason"]) == (
        "CONCEPT_SUMMARY",
        "SUCCEEDED",
        "합성 검증",
    )
