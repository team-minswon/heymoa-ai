"""조립이 프롬프트 대조 태스크를 어느 환경에서 띄우는가.

Langfuse를 안 켠 환경에서 띄우면 대조할 production 자체가 없어서 매 주기 경고만 쌓입니다.
"""

import asyncio
import contextlib
from collections.abc import Mapping
from typing import Any, get_type_hints

import pytest
from pydantic import SecretStr

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.infrastructure import container
from heymoa.infrastructure.config.settings import ObservabilitySettings, RuntimeSettings
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import ProductionPrompts, PromptSource
from heymoa.infrastructure.server import live_contract
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker


def _observability(*, tracing: bool) -> ObservabilitySettings:
    if not tracing:
        return ObservabilitySettings()
    return ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-test"),
        langfuse_secret_key=SecretStr("sk-test"),  # noqa: S106 — 테스트용 자리표시자입니다
    )


def test_추적을_안_켜면_대조_태스크를_안_띄운다() -> None:
    audit = container._start_prompt_audit(_observability(tracing=False), {"chat/meeting": "본문"})

    assert audit is None


def test_container가_context_classifier_port를_서비스로_노출한다() -> None:
    assert get_type_hints(container.Container)["context_classifier"] is ContextClassifier


async def test_추적을_켜면_띄운_태스크가_취소로_조용히_끝난다() -> None:
    """조립이 나갈 때 취소합니다. 여기서 예외가 나오면 종료 경로가 시끄러워집니다."""
    audit = container._start_prompt_audit(_observability(tracing=True), {"chat/meeting": "본문"})
    assert audit is not None
    audit.cancel()

    with contextlib.suppress(asyncio.CancelledError):
        await audit

    assert audit.cancelled()


async def test_대조는_요청_경로의_캐시된_원본을_안_쓴다(monkeypatch: pytest.MonkeyPatch) -> None:
    """캐시된 옛 값으로 대조하면 Langfuse가 죽은 동안에도 계속 `같음`으로 보입니다."""
    seen: list[PromptSource] = []

    async def spy(source: PromptSource, _fallbacks: Mapping[str, str], **_: Any) -> None:
        seen.append(source)

    monkeypatch.setattr(drift, "watch", spy)
    audit = container._start_prompt_audit(_observability(tracing=True), {"chat/meeting": "본문"})
    assert audit is not None
    await audit

    assert isinstance(seen[0], ProductionPrompts)


def test_실시간_context를_끄면_worker_factory도_부르지_않는다() -> None:
    calls = 0

    def factory() -> Any:
        nonlocal calls
        calls += 1
        return object()

    task = container._start_live_dispatch(RuntimeSettings(), factory)

    assert task is None
    assert calls == 0


async def test_server_생성_계약을_pin하면_worker를_background로_시작한다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_contract, "SUPPORTED_SERVER_CONTRACT_SHA", "a" * 40)
    settings = RuntimeSettings(LIVE_CONTEXT_ENABLED=True)
    started = asyncio.Event()

    class Worker(LiveDispatchWorker):
        def __init__(self) -> None:
            pass

        async def run(self) -> None:
            started.set()
            await asyncio.Event().wait()

    task = container._start_live_dispatch(settings, Worker)

    assert task is not None
    await started.wait()
    await container._stop_background(task)
    assert task.cancelled()


async def test_worker를_prompt_audit보다_먼저_취소하고_기다린다() -> None:
    stopped: list[str] = []

    async def background(name: str) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(name)

    worker = asyncio.create_task(background("worker"))
    audit = asyncio.create_task(background("audit"))
    await asyncio.sleep(0)

    await container._stop_background(worker, audit)

    assert stopped == ["worker", "audit"]


async def test_이미_실패한_worker가_prompt_audit_cleanup을_막지_않는다() -> None:
    stopped: list[str] = []

    async def broken_worker() -> None:
        raise RuntimeError("worker failed")

    async def audit_watch() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append("audit")

    worker = asyncio.create_task(broken_worker())
    audit = asyncio.create_task(audit_watch())
    await asyncio.sleep(0)

    await container._stop_background(worker, audit)

    assert stopped == ["audit"]
    assert audit.cancelled()


def test_계약을_pin하기_전에는_enabled_기동을_거부한다() -> None:
    """설정 하나로 미검증 server를 읽고 쓰는 경로를 막습니다."""
    settings = RuntimeSettings(LIVE_CONTEXT_ENABLED=True)

    with pytest.raises(live_contract.UnpinnedServerContractError):
        container._start_live_dispatch(settings, _unreachable_worker)


def _unreachable_worker() -> Any:
    raise AssertionError("계약 검증 전에는 worker를 만들지 않아야 합니다")
