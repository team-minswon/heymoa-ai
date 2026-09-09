import json
from typing import Any

import httpx
import pytest
from sqlalchemy import event

from heymoa.infrastructure.container.lanes import build_analysis_running, build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.app import app_with
from tests.doubles.assembly import _FixedRegistry
from tests.factories.policies import POOL
from tests.integration import test_project_analysis_runs as storage
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model
from tests.unit.presentation import test_project_analysis as wire

factory = storage.factory
payload = wire.payload
URL = "/internal/v1/project-analyses"


@pytest.fixture
async def setup(factory: Any) -> Any:
    callbacks = []
    ack = [204]
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "합성 검증"})

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(ack[0])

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
        app = app_with(project_analysis=service, origins=("https://server.test",))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, callbacks, model, ack


async def test_종결_200도_보관_callback을_다시_보냅니다(setup: Any, payload: Any) -> None:
    client, callbacks, model, ack = setup
    accepted = await client.post(URL, json=payload)
    terminal = await client.post(URL, json=payload)
    assert (accepted.status_code, terminal.status_code) == (202, 200)
    assert terminal.json()["status"] == "TERMINAL" and "result" not in terminal.json()
    assert callbacks[0] == callbacks[1] and json.loads(callbacks[0])["outcome"] == "SUCCEEDED"
    assert terminal.json()["runId"] == accepted.json()["runId"]


async def test_ACK_실패는_같은_POST로_복구합니다(setup: Any, payload: Any) -> None:
    client, callbacks, model, ack = setup
    ack[0] = 500
    assert (await client.post(URL, json=payload)).status_code == 202
    ack[0] = 204
    assert (await client.post(URL, json=payload)).status_code == 200
    assert callbacks[0] == callbacks[1]


@pytest.mark.parametrize("invalid", ["origin", "path", "purpose", "source", "related"])
async def test_입력_오류는_접수_전_400입니다(setup: Any, payload: Any, invalid: str) -> None:
    client, callbacks, model, ack = setup
    if invalid == "origin":
        payload["callbackUrl"] = payload["callbackUrl"].replace("server.test", "untrusted.test")
    elif invalid == "path":
        payload["callbackUrl"] += "/other"
    elif invalid == "purpose":
        payload["purpose"] = "COMPARISON"
    elif invalid == "related":
        # 프로젝트 간 연결에 같은 프로젝트를 두 번 넣은 것. 값 불변식이 접수 전에 거릅니다.
        payload["purpose"] = "CROSS_PROJECT_LINKS"
        payload["inputs"]["related"] = [payload["inputs"]["project"]]
    else:
        payload["inputs"]["project"]["approvalVersion"] = True
    response = await client.post(URL, json=payload)
    assert response.status_code == 400 and response.json()["code"] == "INVALID_REQUEST"
    assert not callbacks and not model.messages


async def test_동일_요청의_바뀐_입력은_409입니다(setup: Any, payload: Any) -> None:
    client, callbacks, model, ack = setup
    await client.post(URL, json=payload)
    payload["inputs"]["project"]["description"] = "바뀐 원본"
    response = await client.post(URL, json=payload)
    assert response.status_code == 409 and response.json()["code"] == "PROJECT_ANALYSIS_CONFLICT"
    assert len(callbacks) == 1


async def test_접수_저장_실패는_503이며_원문을_노출하지_않습니다(
    setup: Any, factory: Any, payload: Any
) -> None:
    client, callbacks, model, ack = setup
    engine = factory.kw["bind"].sync_engine

    def fail(*args: Any) -> None:
        raise OSError("private-db-url")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = await client.post(URL, json=payload)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert response.status_code == 503 and response.json()["code"] == "PROJECT_ANALYSIS_UNAVAILABLE"
    assert "private-db-url" not in response.text and not callbacks and not model.messages


async def test_준비_실패는_접수_후_같은_실행의_callback으로_보입니다(
    setup: Any, payload: Any
) -> None:
    client, callbacks, model, ack = setup
    payload["inputs"]["project"]["complete"] = False
    accepted = await client.post(URL, json=payload)
    terminal = await client.post(URL, json=payload)
    assert (accepted.status_code, terminal.status_code) == (202, 200)
    assert terminal.json()["error"]["code"] == "NEW_SOURCE_REQUIRED"
    assert json.loads(callbacks[0])["error"]["code"] == "NEW_SOURCE_REQUIRED" and not model.messages
