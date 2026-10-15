"""게이트웨이 응답이 지나는 길목에서 실비(`usage.cost`)를 읽습니다.

LangChain 의 Responses API 경로는 응답 metadata 에 정해진 칸만 남겨 `usage.cost` 를 버립니다. 그래서 transport
에서 읽고, 호출 기록기가 응답 id 로 꺼냅니다. **조각은 모으지 않고 받는 즉시 넘깁니다.** 채팅의 지연 기준이 첫
글자입니다. 해석하는 것은 `"usage"` 가 든 SSE 줄뿐입니다.

연결 구성은 LangChain 이 클라이언트를 안 받았을 때 만드는 것과 같습니다(소켓 옵션·연결 상한·시간 한도).
모든 모델이 클라이언트 하나를 나눠 쓰는 것도 같습니다.
"""

import json
from collections import OrderedDict
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import openai
from langchain_openai.chat_models._client_utils import (
    _DEFAULT_CONNECTION_LIMITS,
    _resolve_socket_options,
)

from heymoa.infrastructure.llm.usage import response_holders

__all__ = ["CostLedger", "build_gateway_http_client"]

_DATA = b"data:"
_USAGE_MARK = b'"usage"'

_LEDGER_CAPACITY = 1024
"""기록기가 꺼내 가지 않은 비용을 들고 있는 상한입니다. 응답과 기록기는 거의 동시에 끝나서 몇 개만 쌓입니다."""


class CostLedger:
    """응답 id 별 실비입니다. 꺼내면 지웁니다. 상한을 넘으면 가장 오래된 것부터 버립니다."""

    def __init__(self, capacity: int = _LEDGER_CAPACITY) -> None:
        self._capacity = capacity
        self._costs: OrderedDict[str, float] = OrderedDict()

    def record_cost(self, response_id: str, cost: float) -> None:
        self._costs[response_id] = cost
        while len(self._costs) > self._capacity:
            self._costs.popitem(last=False)

    def take_cost(self, response_id: str) -> float | None:
        return self._costs.pop(response_id, None)


def build_gateway_http_client(
    base_url: str, timeout_seconds: float, ledger: CostLedger
) -> httpx.AsyncClient:
    """모델 호출이 나가는 httpx 클라이언트입니다. 닫는 것은 만든 쪽(조립)입니다."""
    inner = httpx.AsyncHTTPTransport(
        socket_options=list(_resolve_socket_options(None)), limits=_DEFAULT_CONNECTION_LIMITS
    )
    return openai.DefaultAsyncHttpxClient(
        base_url=base_url, timeout=timeout_seconds, transport=_CostTap(inner, ledger)
    )


class _CostTap(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport, ledger: CostLedger) -> None:
        self._inner = inner
        self._ledger = ledger

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        stream = cast(httpx.AsyncByteStream, response.stream)
        return httpx.Response(
            status_code=response.status_code,
            headers=response.headers,
            stream=_TappedStream(stream, self._ledger),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


class _TappedStream(httpx.AsyncByteStream):
    def __init__(self, inner: httpx.AsyncByteStream, ledger: CostLedger) -> None:
        self._inner = inner
        self._ledger = ledger
        self._pending = b""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._inner:
            self._scan(chunk)
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()

    def _scan(self, chunk: bytes) -> None:
        """끝난 줄만 봅니다. 줄이 조각 사이에서 잘리면 다음 조각과 이어서 봅니다."""
        *lines, self._pending = (self._pending + chunk).split(b"\n")
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(_DATA) and _USAGE_MARK in stripped:
                self._record(stripped[len(_DATA) :])

    def _record(self, raw: bytes) -> None:
        try:
            payload: Any = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        for holder in response_holders(payload):
            usage, response_id = holder.get("usage"), holder.get("id")
            cost = usage.get("cost") if isinstance(usage, dict) else None
            if (
                isinstance(response_id, str)
                and isinstance(cost, int | float)
                and not isinstance(cost, bool)
            ):
                self._ledger.record_cost(response_id, float(cost))
