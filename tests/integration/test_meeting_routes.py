import json
import logging
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from sqlalchemy import event

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.infrastructure.container.lanes import build_analysis_running, build_meeting_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from tests.doubles.app import app_with
from tests.doubles.assembly import _FixedRegistry
from tests.doubles.ports import Search, UnreachableProjects, idle_indexing
from tests.factories.policies import POOL
from tests.integration import test_meeting_analysis_runs as storage
from tests.integration.test_meeting_execution import Generation

factory = storage.factory
URL = "/internal/v1/meeting-analyses"


@pytest.fixture
def payload() -> Any:
    return json.loads(
        (Path(__file__).parents[1] / "fixtures/meeting_analysis/request.json").read_text()
    )


@pytest.fixture
async def setup(factory: Any) -> Any:
    callbacks: list[httpx.Request] = []
    ack = [204]

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(ack[0])

    generation = Generation()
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
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, generation, callbacks, ack


async def test_202_후_ACK_실패는_같은_POST의_200과_보관_callback으로_복구합니다(
    setup: Any, payload: Any
) -> None:
    client, generation, callbacks, ack = setup
    ack[0] = 500
    accepted = await client.post(URL, json=payload)
    assert accepted.status_code == 202 and accepted.json()["status"] == "ACCEPTED"
    assert len(callbacks) == 1
    before = list(generation.calls)
    ack[0] = 204
    terminal = await client.post(URL, json=payload)
    assert terminal.status_code == 200 and terminal.json()["status"] == "TERMINAL"
    assert terminal.json()["runId"] == accepted.json()["runId"]
    assert all("result" not in region for region in terminal.json()["regions"])
    assert len(callbacks) == 2 and callbacks[0].content == callbacks[1].content
    assert generation.calls == before


async def test_프로세스_중단은_관계_성공을_보존하고_재생성과_연결됩니다(
    setup: Any, payload: Any
) -> None:
    client, generation, callbacks, ack = setup
    generation.crash = True
    accepted = await client.post(URL, json=payload)
    assert accepted.status_code == 202 and not callbacks
    terminal = await client.post(URL, json=payload)
    body = terminal.json()
    assert terminal.status_code == 200
    assert [r["status"] for r in body["regions"]] == ["SUCCEEDED", "FAILED"]
    assert body["regions"][1]["error"]["code"] == "EXECUTION_INTERRUPTED"
    assert len(generation.calls) == 2 and len(callbacks) == 1
    generation.crash = False
    payload.update(
        requestId=str(new_tsid()), previousRunId=body["runId"], requestedRegions=["EVALUATION"]
    )
    payload["callbackUrl"] = (
        f"https://server.test/internal/v1/callbacks/meeting-analyses/{payload['requestId']}"
    )
    regenerated = await client.post(URL, json=payload)
    assert regenerated.status_code == 202
    latest = json.loads(callbacks[-1].content)
    assert latest["previousRunId"] == body["runId"] and latest["runId"] != body["runId"]
    assert latest["retainedResults"] == [
        {
            "region": "RELATIONS",
            "runId": body["runId"],
            "resultVersion": body["regions"][0]["resultVersion"],
        }
    ]
    assert len(generation.calls) == 3


@pytest.mark.parametrize("invalid", ["origin", "citation", "region", "path"])
async def test_잘못된_입력은_접수와_생성_전에_400입니다(
    setup: Any, payload: Any, invalid: str
) -> None:
    client, generation, callbacks, ack = setup
    if invalid == "origin":
        payload["callbackUrl"] = payload["callbackUrl"].replace("server.test", "attacker.test")
    elif invalid == "citation":
        payload["inputs"]["utterances"] = []
    elif invalid == "region":
        payload["requestedRegions"] = ["RELATIONS", "RELATIONS"]
    else:
        payload["callbackUrl"] += "/other"
    response = await client.post(URL, json=payload)
    assert response.status_code == 400 and response.json()["code"] == "INVALID_REQUEST"
    assert not generation.calls and not callbacks


async def test_동일_요청의_다른_입력은_409입니다(
    setup: Any, payload: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    client, generation, callbacks, ack = setup
    await client.post(URL, json=payload)
    payload["inputs"]["proposals"][0]["content"] = "다른 명제입니다."
    response = await client.post(URL, json=payload)
    assert response.status_code == 409 and response.json()["code"] == "MEETING_ANALYSIS_CONFLICT"
    assert len(generation.calls) == 2 and len(callbacks) == 1
    assert response.json()["message"] == "동일 요청 식별자의 입력이 다릅니다"
    assert f"request_id={payload['requestId']}" in caplog.text
    assert response.json()["message"] in caplog.text
    assert "다른 명제입니다." not in caplog.text


async def test_저장_실패는_503이며_원문을_노출하지_않습니다(
    setup: Any, factory: Any, payload: Any, caplog: pytest.LogCaptureFixture
) -> None:
    client, generation, callbacks, ack = setup
    engine = factory.kw["bind"].sync_engine

    def fail(*args: Any) -> None:
        raise OSError("secret-db-url")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = await client.post(URL, json=payload)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert response.status_code == 503
    assert response.json()["code"] == "MEETING_ANALYSIS_UNAVAILABLE"
    assert "secret-db-url" not in response.text and not generation.calls and not callbacks
    assert "error=OSError" in caplog.text and f"request_id={payload['requestId']}" in caplog.text
    assert "secret-db-url" not in caplog.text


@pytest.mark.parametrize(
    "failure", ["NOT_READY", "SOURCE_BINDING_UNAVAILABLE", "PROGRESS_READ_FAILED"]
)
async def test_실제_조립의_준비_실패도_callback과_200에서_관측됩니다(
    factory: Any, payload: Any, failure: str
) -> None:
    callbacks: list[httpx.Request] = []

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    if failure == "SOURCE_BINDING_UNAVAILABLE":
        payload["inputs"]["read"]["speakerSourceRevision"] = None
    engine = factory.kw["bind"].sync_engine

    def fail_progress(*args: Any) -> None:
        if "live_context_progress" in args[2]:
            raise OSError("progress unavailable")

    policies = load_policies()
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = build_meeting_analysis(
            policies,
            factory.kw["bind"],
            remote,
            _FixedRegistry(None),
            StaticPrompts(policies.prompt_fallbacks),
            list,
            build_analysis_running(factory.kw["bind"], policies.database, capacity=POOL.capacity),
            Search(),  # type: ignore[arg-type]
            UnreachableProjects(),
        )
        app = app_with(meeting_analysis=service, origins=("https://server.test",))
        if failure == "PROGRESS_READ_FAILED":
            event.listen(engine, "before_cursor_execute", fail_progress)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.post(URL, json=payload)).status_code == 202
                terminal = await client.post(URL, json=payload)
        finally:
            if failure == "PROGRESS_READ_FAILED":
                event.remove(engine, "before_cursor_execute", fail_progress)
    assert terminal.status_code == 200 and len(callbacks) == 2
    assert all(r["error"]["code"] == failure for r in terminal.json()["regions"])
    assert all(r["error"]["code"] == failure for r in json.loads(callbacks[0].content)["regions"])


async def test_동시_재접수는_진행중_202를_반환하고_생성을_중복하지_않습니다(
    setup: Any, payload: Any
) -> None:
    client, generation, callbacks, ack = setup
    generation.release = anyio.Event()
    responses: list[httpx.Response] = []

    async def first() -> None:
        responses.append(await client.post(URL, json=payload))

    async with anyio.create_task_group() as group:
        group.start_soon(first)
        await generation.entered.wait()
        try:
            running = await client.post(URL, json=payload)
            assert running.status_code == 202 and running.json()["status"] == "RUNNING"
        finally:
            generation.release.set()
    assert responses[0].status_code == 202
    assert len(generation.calls) == 2 and len(callbacks) == 1
