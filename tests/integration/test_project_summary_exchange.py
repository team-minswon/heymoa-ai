import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from heymoa.application.policies.callback import TrustedOrigins
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.analysis_lanes import build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.presentation.schemas.project_analysis import project_analysis_request
from tests.doubles.assembly import _FixedRegistry
from tests.doubles.database import registry_for
from tests.integration import test_project_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

factory = storage.factory
database = storage.database
REQUESTED_AT = datetime(2026, 10, 1, 10, tzinfo=UTC)
EXCHANGE = Path(__file__).parents[1] / "fixtures/project_analysis/summary_exchange"


class CountedModel(Model):
    calls = 0

    def with_structured_output(self, schema: Any, **options: Any) -> Any:
        self.calls += 1
        return super().with_structured_output(schema, **options)


async def test_서버_원본_요청으로_수신된_요약_형식과_재전달을_재현합니다(
    database: TransactionRunner, factory: Any
) -> None:
    original = (EXCHANGE / "request.json").read_bytes()
    request = json.loads(original)
    expected = json.loads((EXCHANGE / "callback.json").read_bytes())
    result = expected["result"]
    model = CountedModel(
        {
            "statements": result["statements"],
            "criteria": result["criteria"],
            "unavailable_reason": result["unavailableReason"],
        }
    )
    callbacks: list[bytes] = []

    def receive(actual: httpx.Request) -> httpx.Response:
        assert str(actual.url) == request["callbackUrl"]
        callbacks.append(actual.content)
        return httpx.Response(204)

    policies = load_policies()
    origins = TrustedOrigins.of(("http://localhost:8080",), "internal-token")
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = build_project_analysis(
            RuntimeSettings(),
            policies,
            registry_for(database, None),
            remote,
            _FixedRegistry(model),
            StaticPrompts(policies.prompt_fallbacks),
            list,
        )
        parsed = project_analysis_request(request, origins)
        delivered = [await service.execute_queued(parsed, REQUESTED_AT) for _ in range(2)]
    assert (delivered, len(callbacks), model.calls) == ([True, True], 2, 1)
    actual = json.loads(callbacks[0])
    expected.update(runId=actual["runId"], resultVersion=actual["resultVersion"])
    assert (actual, callbacks[0] == callbacks[1]) == (expected, True)
