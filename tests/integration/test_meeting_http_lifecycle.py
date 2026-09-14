from collections.abc import AsyncGenerator
from typing import Any

import anyio
import httpx
import pytest
from starlette.types import Message

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from tests.doubles.app import app_with
from tests.doubles.ports import idle_indexing
from tests.integration import test_meeting_routes as routes
from tests.integration.test_meeting_execution import Generation

factory = routes.factory
payload = routes.payload


class _PausedEvaluation(Generation):
    def __init__(self) -> None:
        super().__init__()
        self.evaluation_started = anyio.Event()
        self.finish_evaluation = anyio.Event()

    async def generate(
        self, job: MeetingAnalysisJob
    ) -> AsyncGenerator[
        tuple[AnalysisRegion, RegionSuccess[RelationResult | EvaluationResult] | RegionFailure]
    ]:
        async for region, outcome in super().generate(job):
            if region is AnalysisRegion.EVALUATION:
                self.evaluation_started.set()
                await self.finish_evaluation.wait()
            yield region, outcome


@pytest.fixture
async def setup(factory: Any) -> Any:
    sent: list[Message] = []
    callbacks: list[bytes] = []
    generation = _PausedEvaluation()

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = MeetingExecution(
            PgMeetingRuns(factory),
            PgSingleFlight(factory.kw["bind"]),
            generation,
            HttpMeetingResultNotifier(remote),
            identifier_factory=new_tsid,
            input_version_factory=input_version,
            indexing=idle_indexing(),
            indexing_timeout_seconds=1.0,
        )
        app = app_with(meeting_analysis=service, origins=("https://server.test",))

        async def record(scope: Any, receive: Any, send: Any) -> None:
            async def capture(message: Message) -> None:
                sent.append(message)
                await send(message)

            await app(scope, receive, capture)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=record), base_url="http://test"
        ) as client:
            yield client, generation, sent, callbacks


async def test_모델이_대기하는_동안_202_본문은_이미_전송되었습니다(
    setup: Any, payload: Any
) -> None:
    client, generation, sent, callbacks = setup
    generation.release = anyio.Event()

    async def request() -> None:
        await client.post(routes.URL, json=payload)

    async with anyio.create_task_group() as group:
        group.start_soon(request)
        try:
            with anyio.fail_after(5):
                await generation.entered.wait()
            assert [(m["type"], m.get("status"), m.get("more_body", False)) for m in sent] == [
                ("http.response.start", 202, False),
                ("http.response.body", None, False),
            ]
        finally:
            generation.release.set()
            generation.finish_evaluation.set()


async def test_HTTP_작업_취소_후_재접수는_보관_관계만_살리고_평가를_중단합니다(
    setup: Any, payload: Any
) -> None:
    client, generation, sent, callbacks = setup
    returned: list[httpx.Response] = []

    async def request() -> None:
        returned.append(await client.post(routes.URL, json=payload))

    async with anyio.create_task_group() as group:
        group.start_soon(request)
        with anyio.fail_after(5):
            await generation.evaluation_started.wait()
        group.cancel_scope.cancel()
    recovered = await client.post(routes.URL, json=payload)
    body = recovered.json()
    assert (
        returned,
        recovered.status_code,
        [(r["status"], (r["error"] or {}).get("code")) for r in body["regions"]],
        len(generation.calls),
        len(callbacks),
    ) == ([], 200, [("SUCCEEDED", None), ("FAILED", "EXECUTION_INTERRUPTED")], 2, 1)
