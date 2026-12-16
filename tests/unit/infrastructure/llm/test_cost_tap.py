"""실비 길목 — 조각을 모으지 않고 넘기면서 응답 id 별 `usage.cost` 를 읽는지 봅니다."""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping

import httpx
import openai
import pytest

from heymoa.infrastructure.llm.gateway.cost_tap import (
    CostLedger,
    _CostTap,
    build_gateway_http_client,
)

COMPLETED = {
    "type": "response.completed",
    "response": {"id": "resp-1", "usage": {"input_tokens": 10, "output_tokens": 2, "cost": 0.0012}},
}


def _sse(*events: Mapping[str, object]) -> bytes:
    return b"".join(b"data: " + json.dumps(event).encode() + b"\n\n" for event in events)


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], gate: asyncio.Event | None = None) -> None:
        self._chunks = chunks
        self._gate = gate

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._chunks[0]
        if self._gate is not None:
            await self._gate.wait()
        for chunk in self._chunks[1:]:
            yield chunk


class _Inner(httpx.AsyncBaseTransport):
    def __init__(self, stream: httpx.AsyncByteStream) -> None:
        self._stream = stream

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=self._stream)


async def _consume(stream: httpx.AsyncByteStream, ledger: CostLedger) -> None:
    async with httpx.AsyncClient(transport=_CostTap(_Inner(stream), ledger)) as client:
        async with client.stream("POST", "https://gateway.test/v1/responses") as response:
            async for _ in response.aiter_raw():
                pass


async def test_완료_사건의_실비를_응답_id로_남긴다() -> None:
    ledger = CostLedger()
    await _consume(_Chunks([_sse({"type": "response.created"}), _sse(COMPLETED)]), ledger)
    assert ledger.take_cost("resp-1") == 0.0012


async def test_줄이_조각_사이에서_잘려도_읽는다() -> None:
    ledger = CostLedger()
    body = _sse(COMPLETED)
    await _consume(_Chunks([body[:30], body[30:]]), ledger)
    assert ledger.take_cost("resp-1") == 0.0012


async def test_실비가_없으면_남기지_않는다() -> None:
    ledger = CostLedger()
    event = {
        "type": "response.completed",
        "response": {"id": "resp-1", "usage": {"input_tokens": 1}},
    }
    await _consume(_Chunks([_sse(event)]), ledger)
    assert ledger.take_cost("resp-1") is None


async def test_첫_조각은_스트림이_끝나기_전에_넘어간다() -> None:
    gate = asyncio.Event()
    stream = _Chunks([b"data: first\n\n", _sse(COMPLETED)], gate)
    async with httpx.AsyncClient(transport=_CostTap(_Inner(stream), CostLedger())) as client:
        async with client.stream("POST", "https://gateway.test/v1/responses") as response:
            chunks = response.aiter_raw()
            first = await asyncio.wait_for(anext(chunks), timeout=1)
            gate.set()
            async for _ in chunks:
                pass
    assert first == b"data: first\n\n"


def test_장부는_상한을_넘으면_오래된_것부터_버린다() -> None:
    ledger = CostLedger(capacity=2)
    for index in range(3):
        ledger.record_cost(f"resp-{index}", 0.1)
    assert ledger.take_cost("resp-0") is None


def test_게이트웨이_클라이언트는_SDK_기본_클라이언트다() -> None:
    client = build_gateway_http_client("https://gateway.test/v1", 30.0, CostLedger())
    assert isinstance(client, openai.DefaultAsyncHttpxClient)


def test_게이트웨이_클라이언트의_시간_한도는_정책_값이다() -> None:
    client = build_gateway_http_client("https://gateway.test/v1", 30.0, CostLedger())
    assert client.timeout == httpx.Timeout(30.0)


async def _passed_bytes(stream: httpx.AsyncByteStream, ledger: CostLedger) -> bytes:
    async with httpx.AsyncClient(transport=_CostTap(_Inner(stream), ledger)) as client:
        async with client.stream("POST", "https://gateway.test/v1/responses") as response:
            return b"".join([chunk async for chunk in response.aiter_raw()])


async def test_넘기는_바이트는_받은_그대로다() -> None:
    body = _sse({"type": "response.created"}, COMPLETED)
    assert await _passed_bytes(_Chunks([body[:17], body[17:40], body[40:]]), CostLedger()) == body


async def test_깨진_사용량_줄은_건너뛰고_스트림은_이어진다() -> None:
    ledger = CostLedger()
    body = b'data: {"usage": \n\n' + _sse(COMPLETED)
    passed = await _passed_bytes(_Chunks([body]), ledger)
    assert (passed, ledger.take_cost("resp-1")) == (body, 0.0012)


async def test_응답_id가_없으면_남기지_않는다() -> None:
    ledger = CostLedger()
    event = {"type": "response.completed", "response": {"usage": {"cost": 0.5}}}
    await _consume(_Chunks([_sse(event)]), ledger)
    assert ledger._costs == {}


class _Broken(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b"data: first\n\n"
        raise httpx.ReadError("끊김")


async def test_게이트웨이_스트림이_끊기면_오류가_그대로_올라간다() -> None:
    with pytest.raises(httpx.ReadError):
        await _consume(_Broken(), CostLedger())
