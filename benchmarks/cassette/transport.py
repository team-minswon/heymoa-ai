"""모델 호출을 카세트로 보내는 transport 입니다.

**모델 클래스를 감싸지 않습니다.** `ChatOpenAI` 가 http 클라이언트를 받으므로 그 자리를
바꾸면 구조화 출력·도구 바인딩·스트리밍·Responses API 가 전부 제품 코드로 돕니다. 모델을
감싸면 어느 내부 경로가 불리는지를 우리가 흉내 내야 하고, 그 흉내가 어긋나는 날 회차는
통과하는데 배포는 다르게 돕니다.
"""

import httpx

from benchmarks.cassette.store import Cassette, CassetteMissError, Mode, Reply, key_of

__all__ = ["build_cassette_transport"]

_KEEP = ("content-type",)
"""되돌려줄 헤더입니다. 나머지는 그 호출 때의 사정이라 재생에 싣지 않습니다."""


def build_cassette_transport(
    mode: Mode, cassette: Cassette, inner: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncBaseTransport:
    """모드에 맞는 transport 를 만듭니다.

    Args:
        inner: 실제로 나가는 transport 입니다. 재생 모드에서는 안 씁니다.

    Raises:
        ValueError: 나가야 하는 모드인데 안쪽 transport 가 없습니다.
    """
    if mode is Mode.REPLAY:
        return _ReplayTransport(cassette)
    if inner is None:
        raise ValueError(f"{mode} 모드는 나가는 transport 가 필요합니다")
    if mode is Mode.LIVE:
        return inner
    return _RecordTransport(cassette, inner)


class _ReplayTransport(httpx.AsyncBaseTransport):
    """저장된 것만 냅니다. 없으면 실패합니다."""

    def __init__(self, cassette: Cassette) -> None:
        self._cassette = cassette

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = _key(request)
        reply = self._cassette.find(key)
        if reply is None:
            raise CassetteMissError(
                f"{request.method} {request.url.path}: 카세트에 없습니다 ({key})"
            )
        return httpx.Response(reply.status, headers=reply.headers, content=reply.body)


class _RecordTransport(httpx.AsyncBaseTransport):
    """나가는 응답을 저장합니다."""

    def __init__(self, cassette: Cassette, inner: httpx.AsyncBaseTransport) -> None:
        self._cassette = cassette
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        # 스트림을 다 읽어 저장하고 같은 바이트로 새로 만듭니다. 안 읽고 넘기면 SDK 가
        # 소비한 뒤라 저장할 것이 남지 않습니다.
        body = await response.aread()
        await response.aclose()
        headers = {name: response.headers[name] for name in _KEEP if name in response.headers}
        self._cassette.save(_key(request), Reply(response.status_code, headers, body))
        return httpx.Response(response.status_code, headers=headers, content=body)


def _key(request: httpx.Request) -> str:
    return key_of(request.method, request.url.path, request.content)
