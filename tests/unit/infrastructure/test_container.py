"""조립이 프롬프트 대조 태스크를 어느 환경에서 띄우는가.

Langfuse를 안 켠 환경에서 띄우면 대조할 production 자체가 없어서 매 주기 경고만 쌓입니다.
"""

import asyncio
import contextlib
from collections.abc import Mapping
from typing import Any, cast

import pytest
from pydantic import SecretStr

from heymoa.infrastructure import container
from heymoa.infrastructure.config.settings import ObservabilitySettings, RuntimeSettings
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import ProductionPrompts, PromptSource
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.policies.loading import load_policies

POLICIES = load_policies()


def _observability(*, tracing: bool) -> ObservabilitySettings:
    if not tracing:
        return ObservabilitySettings()
    return ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-test"),
        langfuse_secret_key=SecretStr("sk-test"),  # noqa: S106 — 테스트용 자리표시자입니다
    )


def test_추적을_안_켜면_대조_태스크를_안_띄운다() -> None:
    audit = container._start_prompt_audit(
        _observability(tracing=False), POLICIES, {"chat/meeting": "본문"}
    )

    assert audit is None


async def test_추적을_켜면_띄운_태스크가_취소로_조용히_끝난다() -> None:
    """조립이 나갈 때 취소합니다. 여기서 예외가 나오면 종료 경로가 시끄러워집니다."""
    audit = container._start_prompt_audit(
        _observability(tracing=True), POLICIES, {"chat/meeting": "본문"}
    )
    assert audit is not None
    audit.cancel()

    with contextlib.suppress(asyncio.CancelledError):
        await audit

    assert audit.cancelled()


async def test_대조는_요청_경로의_캐시된_원본을_안_쓴다(monkeypatch: pytest.MonkeyPatch) -> None:
    """캐시된 옛 값으로 대조하면 Langfuse가 죽은 동안에도 계속 `같음`으로 보입니다."""
    seen: list[PromptSource] = []

    async def spy(source: PromptSource, _fallbacks: Mapping[str, str], _interval: float) -> None:
        seen.append(source)

    monkeypatch.setattr(drift, "watch", spy)
    audit = container._start_prompt_audit(
        _observability(tracing=True), POLICIES, {"chat/meeting": "본문"}
    )
    assert audit is not None
    await audit

    assert isinstance(seen[0], ProductionPrompts)


class _Worker:
    async def run(self) -> None:
        await asyncio.Event().wait()


async def test_배경_태스크를_등록한_순서로_취소하고_기다린다() -> None:
    stopped: list[str] = []

    async def background(name: str) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(name)

    first = asyncio.create_task(background("first"))
    audit = asyncio.create_task(background("audit"))
    await asyncio.sleep(0)

    await container._stop_background(first, audit)

    assert stopped == ["first", "audit"]


async def test_이미_실패한_배경_태스크가_나머지_cleanup을_막지_않는다() -> None:
    stopped: list[str] = []

    async def broken() -> None:
        raise RuntimeError("배경 태스크 실패")

    async def audit_watch() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append("audit")

    first = asyncio.create_task(broken())
    audit = asyncio.create_task(audit_watch())
    await asyncio.sleep(0)

    await container._stop_background(first, audit)

    assert stopped == ["audit"]
    assert audit.cancelled()


def test_실시간_context를_끄면_worker_factory도_안_부른다() -> None:
    calls = 0

    def factory() -> Any:
        nonlocal calls
        calls += 1
        raise AssertionError("꺼져 있으면 안 부릅니다")

    assert container._start_live_lane(RuntimeSettings(), factory) == ()


async def test_실시간_context를_켜면_worker를_background로_띄운다() -> None:
    (task,) = container._start_live_lane(
        RuntimeSettings(LIVE_CONTEXT_ENABLED=True),
        lambda: [(cast(Any, _Worker()), "live-dispatch")],
    )

    task.cancel()


def _consumer(client: Any, handler: Any, *, label: str = "회의 분석") -> Any:
    from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

    return AnalysisQueueConsumer(
        client.open,
        client.queue,
        handler,
        workers=1,
        event_type="MEETING_ANALYSIS_REQUESTED",
        label=label,
        observer=QueueConsumerObserver(),
        queue_policy=POLICIES.analysis_queue,
    )


async def test_꺼질_때_채팅_턴이_없어도_처리_중인_회의_분석을_마치고_나머지를_끈다() -> None:
    """lifespan 의 턴 드레인은 채팅만 기다립니다. 분석을 곧바로 취소하면 처음부터 다시 돕니다."""
    from tests.unit.infrastructure.test_analysis_queue_consumer import (
        FakeSqs,
        Handler,
        _body,
        _settle,
    )

    client = FakeSqs(_body("a"))
    handler = Handler()
    consumer = _consumer(client, handler)
    analysis = asyncio.create_task(consumer.run())
    other = asyncio.create_task(_Worker().run())
    await _settle()

    shutdown = asyncio.create_task(container._stop_workers([(consumer, analysis)], other))
    await _settle()
    assert other.done() and not analysis.done(), "나머지 배경 작업을 끄는 동안에도 분석은 돕니다"
    handler.gate("a").set()
    await asyncio.wait_for(shutdown, 5)

    assert client.deleted == ["r0"], "마친 분석은 지웁니다 — 재배달로 다시 돌지 않습니다"
    assert len(client.receives) == 1, "끄기 시작한 뒤에는 새로 받지 않습니다"


async def test_분석_소비자가_먼저_끝난_뒤에도_나머지를_끄고_돌아온다() -> None:
    """lifespan 의 stop_intake 로 소비자가 먼저 끝나면 컨테이너의 두 번째 stop() 이 아무것도 안 합니다."""
    from tests.unit.infrastructure.test_analysis_queue_consumer import FakeSqs, Handler, _settle

    client = FakeSqs()
    consumer = _consumer(client, Handler())
    analysis = asyncio.create_task(consumer.run())
    other = asyncio.create_task(_Worker().run())
    await _settle()
    consumer.stop()
    client.wake()
    await asyncio.wait_for(analysis, 5)

    await asyncio.wait_for(container._stop_workers([(consumer, analysis)], other), 5)

    assert other.cancelled()


async def test_분석_소비자_둘을_함께_멈추고_둘_다_끝나길_기다립니다() -> None:
    """회의·프로젝트 소비자가 각자 일꾼으로 돕니다. 어느 쪽도 취소해 버리지 않고 끝내게 합니다."""
    from tests.unit.infrastructure.test_analysis_queue_consumer import (
        FakeSqs,
        Handler,
        _body,
        _settle,
    )

    clients = {"meeting": FakeSqs(_body("a")), "project": FakeSqs(queue="heymoa-project-analysis")}
    handlers = {"meeting": Handler(), "project": Handler()}
    consumers = [
        _consumer(clients[kind], handlers[kind], label=kind) for kind in ("meeting", "project")
    ]
    tasks = [asyncio.create_task(consumer.run()) for consumer in consumers]
    await _settle()

    shutdown = asyncio.create_task(
        container._stop_workers(list(zip(consumers, tasks, strict=True)), None)
    )
    await _settle()
    clients["project"].wake()
    await asyncio.wait_for(tasks[1], 5)
    assert tasks[1].done() and not tasks[0].done(), "도는 회의 분석이 끝나길 기다립니다"
    assert all(consumer.is_stopped() for consumer in consumers)
    handlers["meeting"].gate("a").set()
    await asyncio.wait_for(shutdown, 5)

    assert all(task.done() for task in tasks)


def test_SQS_클라이언트_설정이_정책의_시한과_시도_횟수를_싣는다() -> None:
    """기본값(시도당 60초 · 5회)이면 연장 호출 하나가 5분 매달립니다."""
    from heymoa.infrastructure.container.adapters import sqs_client_config

    queue = POLICIES.analysis_queue
    config = sqs_client_config(queue)

    assert (config.connect_timeout, config.read_timeout, config.retries) == (
        queue.connect_timeout_seconds,
        queue.read_timeout_seconds,
        {"total_max_attempts": queue.max_attempts, "mode": "standard"},
    )


def test_임대_갱신_플래그를_끄면_lane_에_갱신_정책을_안_넘긴다() -> None:
    """되돌리는 손잡이입니다. 끈 lane 은 claim 때 한 번 적는 옛 임대로 돕니다."""
    from heymoa.infrastructure.container.analysis_lanes import _lease_renewal

    assert (
        _lease_renewal(RuntimeSettings(ANALYSIS_LEASE_RENEWAL_ENABLED=False), POLICIES),
        _lease_renewal(RuntimeSettings(ANALYSIS_LEASE_RENEWAL_ENABLED=True), POLICIES),
    ) == (None, POLICIES.analysis_queue.lease_renewal)
