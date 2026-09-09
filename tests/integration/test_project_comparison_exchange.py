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
from tests.integration.test_project_summary_exchange import CountedModel

factory = storage.factory
SOURCE = Path(__file__).parents[1] / "fixtures/project_analysis/comparison_exchange/request.json"


async def test_서버_비교_원문이_준비되지_않으면_모델_없이_실패를_재전달합니다(
    factory: Any, tmp_path: Path
) -> None:
    original = SOURCE.read_bytes()
    payload = json.loads(original)
    model = CountedModel({})
    callbacks: list[bytes] = []

    def receive(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == payload["callbackUrl"]
        callbacks.append(request.content)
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
    assert ([r.status_code for r in responses], len(callbacks), model.calls) == ([202, 200], 2, 0)
    body = json.loads(callbacks[0])
    assert (
        body["requestId"],
        body["noteId"],
        body["outcome"],
        body["error"]["code"],
        body["result"],
        body["resultVersion"],
        callbacks[0] == callbacks[1],
    ) == (
        payload["requestId"],
        payload["inputs"]["meeting"]["noteId"],
        "FAILED",
        "NOT_READY",
        None,
        None,
        True,
    )
    assert responses[0].json()["runId"] == responses[1].json()["runId"] == body["runId"]
    for name, raw in zip(
        ("callback.json", "receipt.json", "terminal-receipt.json"),
        (callbacks[0], responses[0].content, responses[1].content),
        strict=True,
    ):
        (tmp_path / name).write_bytes(raw)
    print(f"comparison_exchange={tmp_path}")
