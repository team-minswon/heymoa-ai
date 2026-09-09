import json
from pathlib import Path
from typing import Any

import httpx

from heymoa.infrastructure.container.lanes import build_analysis_running, build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.app import app_with
from tests.doubles.assembly import _FixedRegistry
from tests.factories.policies import POOL
from tests.integration import test_project_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

factory = storage.factory
EXCHANGE = Path(__file__).parents[1] / "fixtures/project_analysis/summary_exchange"


class CountedModel(Model):
    calls = 0

    def with_structured_output(self, schema: Any, **options: Any) -> Any:
        self.calls += 1
        return super().with_structured_output(schema, **options)


async def test_서버_원본_요청으로_수신된_요약_형식과_재전달을_재현합니다(factory: Any) -> None:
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
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = build_project_analysis(
            policies,
            factory.kw["bind"],
            remote,
            _FixedRegistry(model),
            StaticPrompts(policies.prompt_fallbacks),
            list,
            build_analysis_running(factory.kw["bind"], policies.database, capacity=POOL.capacity),
        )
        app = app_with(project_analysis=service, origins=("http://localhost:8080",))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://ai"
        ) as client:
            responses = [
                await client.post(
                    "/internal/v1/project-analyses",
                    content=original,
                    headers={"Content-Type": "application/json"},
                )
                for _ in range(2)
            ]
    assert ([item.status_code for item in responses], len(callbacks), model.calls) == (
        [202, 200],
        2,
        1,
    )
    actual = json.loads(callbacks[0])
    expected.update(runId=actual["runId"], resultVersion=actual["resultVersion"])
    assert (actual, callbacks[0] == callbacks[1]) == (expected, True)
    assert (
        responses[0].json()["runId"],
        responses[1].json()["runId"],
        responses[1].json()["resultVersion"],
    ) == (actual["runId"], actual["runId"], actual["resultVersion"])
