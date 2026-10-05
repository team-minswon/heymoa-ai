"""큐로 받은 프로젝트 분석이 실제 조립으로 끝까지 도는가 — 되묻기 본문 파싱부터 callback 까지 (APP-786)."""

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import event

from heymoa.application.dto.project_analysis.run import ProjectRunConflictError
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
from tests.unit.presentation import test_project_analysis as wire

factory = storage.factory
database = storage.database
payload = wire.payload
ORIGINS = TrustedOrigins.of(("https://server.test",), "internal-token")
REQUESTED_AT = datetime(2026, 10, 1, 10, tzinfo=UTC)


@pytest.fixture
async def setup(database: TransactionRunner, factory: Any) -> Any:
    callbacks = []
    ack = [204]
    model = Model({"statements": [], "criteria": "원본", "unavailable_reason": "합성 검증"})

    def receive(request: httpx.Request) -> httpx.Response:
        callbacks.append(request.content)
        return httpx.Response(ack[0])

    policies = load_policies()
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
        yield service, callbacks, model, ack


async def _run(service: Any, body: dict[str, Any]) -> bool:
    delivered: bool = await service.execute_queued(
        project_analysis_request(body, ORIGINS), REQUESTED_AT
    )
    return delivered


async def test_종결한_요청은_모델을_다시_부르지_않고_같은_callback을_다시_보냅니다(
    setup: Any, payload: Any
) -> None:
    service, callbacks, model, ack = setup

    assert await _run(service, payload) is True
    prompted = len(model.messages)
    assert await _run(service, payload) is True

    assert callbacks[0] == callbacks[1] and json.loads(callbacks[0])["outcome"] == "SUCCEEDED"
    assert prompted > 0 and len(model.messages) == prompted


async def test_ACK_실패는_같은_메시지의_재수신으로_복구합니다(setup: Any, payload: Any) -> None:
    service, callbacks, model, ack = setup
    ack[0] = 500
    with pytest.raises(httpx.HTTPStatusError):
        await _run(service, payload)
    prompted = len(model.messages)
    ack[0] = 204

    assert await _run(service, payload) is True

    assert callbacks[0] == callbacks[1] and prompted > 0 and len(model.messages) == prompted


async def test_동일_요청의_바뀐_입력은_충돌입니다(setup: Any, payload: Any) -> None:
    service, callbacks, model, ack = setup
    await _run(service, payload)
    payload["inputs"]["project"]["description"] = "바뀐 원본"

    with pytest.raises(ProjectRunConflictError):
        await _run(service, payload)

    assert len(callbacks) == 1


async def test_저장_실패는_올라가_메시지를_남기고_원문을_callback_으로_내지_않습니다(
    setup: Any, database: TransactionRunner, payload: Any
) -> None:
    service, callbacks, model, ack = setup
    engine = database.engine

    def fail(*args: Any) -> None:
        raise OSError("private-db-url")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError, match="private-db-url"):
            await _run(service, payload)
    finally:
        event.remove(engine, "before_cursor_execute", fail)

    assert not callbacks and not model.messages


async def test_준비_실패는_같은_실행의_실패_callback으로_보입니다(setup: Any, payload: Any) -> None:
    service, callbacks, model, ack = setup
    payload["inputs"]["project"]["complete"] = False

    assert await _run(service, payload) is True

    assert json.loads(callbacks[0])["error"]["code"] == "NEW_SOURCE_REQUIRED" and not model.messages
