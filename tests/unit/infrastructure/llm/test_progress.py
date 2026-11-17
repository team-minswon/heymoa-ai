"""채팅 모델 스트림의 진행 감시 — 멈춘 스트림과 잘린 응답이 실패로 끝나는가.

간격은 짧게 주입합니다. 멈춘 소스는 실제로 `await` 에 매달립니다 — 값만 흉내 내면
감시가 없어도 시험이 끝나서 아무것도 못 잽니다.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI

from heymoa.application.policies.failures import LLM_PROVIDER_ERROR, TIMEOUT, code_of
from heymoa.application.policies.nodes import Capability
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.llm.gateway import client_factory
from heymoa.infrastructure.llm.gateway.progress import WatchedChatOpenAI, watch_progress

GAP = 0.01
BOUND = 0.5
"""감시가 없으면 멈춘 소스가 끝나지 않습니다. 시험이 매달리지 않게 거는 바깥 상한입니다."""


def _chunk(**message: Any) -> ChatGenerationChunk:
    return ChatGenerationChunk(message=AIMessageChunk(**{"content": "", **message}))


def _text(text: str) -> ChatGenerationChunk:
    return _chunk(content=[{"type": "text", "text": text}])


def _last(status: str = "completed") -> ChatGenerationChunk:
    return _chunk(content=[], chunk_position="last", response_metadata={"status": status})


async def _hang() -> None:
    await asyncio.Event().wait()


async def _collect(source: AsyncIterator[ChatGenerationChunk]) -> list[ChatGenerationChunk]:
    async def run() -> list[ChatGenerationChunk]:
        return [chunk async for chunk in watch_progress(source, GAP)]

    return await asyncio.wait_for(run(), BOUND)


async def _failure(source: AsyncIterator[ChatGenerationChunk]) -> str:
    with pytest.raises(DomainError) as caught:
        await _collect(source)
    return code_of(caught.value)


async def test_첫_진행_뒤_진행이_끊기면_TIMEOUT() -> None:
    async def stalled() -> AsyncGenerator[ChatGenerationChunk, None]:
        yield _text("가")
        await _hang()
        yield _last()  # pragma: no cover

    assert await _failure(stalled()) == TIMEOUT


async def test_내용_없는_청크는_진행이_아니라서_시계를_되돌리지_않는다() -> None:
    async def idle() -> AsyncGenerator[ChatGenerationChunk, None]:
        yield _text("가")
        while True:
            await asyncio.sleep(GAP / 5)
            yield _chunk()

    assert await _failure(idle()) == TIMEOUT


async def test_완료_신호_없이_끝나면_LLM_PROVIDER_ERROR() -> None:
    async def cut() -> AsyncGenerator[ChatGenerationChunk, None]:
        yield _text("가")

    assert await _failure(cut()) == LLM_PROVIDER_ERROR


async def test_잘린_응답은_LLM_PROVIDER_ERROR() -> None:
    async def truncated() -> AsyncGenerator[ChatGenerationChunk, None]:
        yield _text("가")
        yield _last("incomplete")

    assert await _failure(truncated()) == LLM_PROVIDER_ERROR


async def test_첫_진행_전의_긴_대기는_실패가_아니다() -> None:
    async def slow_start() -> AsyncGenerator[ChatGenerationChunk, None]:
        await asyncio.sleep(GAP * 4)
        yield _text("가")
        yield _chunk(tool_call_chunks=[{"name": "search", "args": "", "id": "c1", "index": 0}])
        yield _last()

    assert len(await _collect(slow_start())) == 3


def test_감시를_켠_자리만_감시하는_클라이언트를_만든다() -> None:
    def build(watch: bool) -> object:
        options = client_factory.ClientOptions(
            model="openai/gpt-test",
            effort="low",
            capabilities=frozenset({Capability.TOOLS}),
            providers=("test",),
            watch_progress=watch,
        )
        return client_factory.build(options, "sk-test", "https://gw.test/v1", timeout_seconds=1)

    assert isinstance(build(True), WatchedChatOpenAI) and not isinstance(
        build(False), WatchedChatOpenAI
    )


async def test_노드가_부르는_ainvoke_도_감시를_지난다(monkeypatch: pytest.MonkeyPatch) -> None:
    async def stalled(*_: Any, **__: Any) -> AsyncGenerator[ChatGenerationChunk, None]:
        yield _text("가")
        await _hang()
        yield _last()  # pragma: no cover

    monkeypatch.setattr(ChatOpenAI, "_astream", stalled)
    client = WatchedChatOpenAI(
        model="openai/gpt-test", api_key="sk-test", streaming=True, gap_seconds=GAP
    )

    with pytest.raises(DomainError) as caught:
        await asyncio.wait_for(client.ainvoke("질문"), BOUND)

    assert code_of(caught.value) == TIMEOUT
