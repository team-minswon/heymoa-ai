"""모델 호출을 카세트로 보내는 transport 입니다.

**모델 클래스를 감싸지 않습니다.** `ChatOpenAI` 가 http 클라이언트를 받으므로 그 자리를
바꾸면 구조화 출력·도구 바인딩·스트리밍·Responses API 가 전부 제품 코드로 돕니다. 모델을
감싸면 어느 내부 경로가 불리는지를 우리가 흉내 내야 하고, 그 흉내가 어긋나는 날 실험은
통과하는데 배포는 다르게 돕니다.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.budget.reading import read_actual_cost, read_model, read_served, read_usage
from benchmarks.cassette.store import Cassette, CassetteMissError, Mode, Reply, key_of

__all__ = ["Gateway", "Touched", "build_cassette_transport"]

Gateway = Callable[[], httpx.AsyncBaseTransport]
"""게이트웨이로 실제로 나가는 transport 를 부를 때마다 새로 만듭니다. 쓰는 쪽이 닫습니다."""

_KEEP = ("content-type",)
"""되돌려줄 헤더입니다. 나머지는 그 호출 때의 사정이라 재생에 싣지 않습니다."""


@dataclass
class Touched:
    """이번 실험이 읽거나 쓴 키입니다.

    카세트는 실험끼리 나눠 씁니다 — 안 그러면 실험을 새로 만들 때마다 기준선을 다시 삽니다.
    그래서 "카세트에 무엇이 들었나" 는 실험을 안 가리키고, **이 실험이 무엇을 봤나** 가
    기록에 남을 값입니다.
    """

    seen: dict[str, str] = field(default_factory=dict)
    """본 키와 그때 받은 응답의 지문입니다. 키만 두면 같은 키의 응답을 다시 녹음해 바꿔도
    지문이 같아서, 다른 답을 읽은 실험이 기록에서 앞 실험과 구분되지 않습니다."""

    misses: set[str] = field(default_factory=set)
    """재생할 응답이 없던 키입니다. SDK 가 이 실패를 연결 오류로 감싸서 원인이 사라집니다."""

    served: set[tuple[str, str]] = field(default_factory=set)
    """응답이 밝힌 `(실제 모델, provider)` 입니다. 재생이면 녹음 당시 응답의 값입니다."""

    @property
    def keys(self) -> set[str]:
        return set(self.seen)

    def mark(self, key: str, body: bytes) -> None:
        self.seen[key] = hashlib.sha256(body).hexdigest()
        if (served := read_served(body)) is not None:
            self.served.add(served)

    def digest(self) -> str:
        marks = hashlib.sha256()
        for key, body in sorted(self.seen.items()):
            marks.update(key.encode())
            marks.update(body.encode())
        return marks.hexdigest()


def build_cassette_transport(
    mode: Mode,
    cassette: Cassette,
    inner: httpx.AsyncBaseTransport | None = None,
    touched: Touched | None = None,
    *,
    meter: Meter,
    role: Role = Role.PRODUCT,
) -> httpx.AsyncBaseTransport:
    """모드에 맞는 transport 를 만듭니다.

    Args:
        inner: 실제로 나가는 transport 입니다. 재생 모드에서는 안 씁니다.
        meter: 호출을 세는 자리입니다. 나가는 모드는 요청마다 이것으로 먼저 막습니다.
        role: 누구의 호출로 셀지입니다. 판정자 호출은 제품 비용과 따로 셉니다.

    Raises:
        ValueError: 나가야 하는 모드인데 안쪽 transport 가 없습니다.
    """
    marks = touched or Touched()
    if mode is Mode.REPLAY:
        return _ReplayTransport(cassette, marks, meter, role)
    if inner is None:
        raise ValueError(f"{mode} 모드는 나가는 transport 가 필요합니다")
    save = cassette.save if mode is Mode.RECORD else _discard
    return _GatewayTransport(inner, marks, meter, role, save=save)


class _ReplayTransport(httpx.AsyncBaseTransport):
    """저장된 것만 냅니다. 없으면 실패합니다. 토큰은 녹음 당시 값으로 셉니다."""

    def __init__(self, cassette: Cassette, touched: Touched, meter: Meter, role: Role) -> None:
        self._cassette = cassette
        self._touched = touched
        self._meter = meter
        self._role = role

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = _key(request)
        reply = self._cassette.find(key)
        if reply is None:
            self._touched.misses.add(key)
            self._touched.mark(key, b"")
            raise CassetteMissError(
                f"{request.method} {request.url.path}: 카세트에 없습니다 ({key})"
            )
        self._touched.mark(key, reply.body)
        self._meter.record(self._role, read_model(request.content), read_usage(reply.body))
        return httpx.Response(reply.status, headers=reply.headers, content=reply.body)


_NOT_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
    httpx.UnsupportedProtocol,
    httpx.LocalProtocolError,
)
"""요청이 게이트웨이에 닿기 전에 난 실패입니다. 청구될 수 없어 값을 못 매긴 호출로 세지 않습니다."""


_Save = Callable[[str, Reply], None]
"""나간 응답을 어디에 남기나입니다. 녹음은 카세트에 저장하고 실황은 버립니다."""


def _discard(_key: str, _reply: Reply) -> None:
    """실황은 카세트에 남기지 않습니다."""


class _GatewayTransport(httpx.AsyncBaseTransport):
    """나가기 전에 계측으로 막고, 나간 응답을 세고, 주입한 저장 전략에 넘깁니다."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        touched: Touched,
        meter: Meter,
        role: Role,
        *,
        save: _Save,
    ) -> None:
        self._inner = inner
        self._touched = touched
        self._meter = meter
        self._role = role
        self._save = save

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        model = read_model(request.content)
        self._meter.require_call(model)
        # 스트림을 다 읽어 저장하고 같은 바이트로 새로 만듭니다. 안 읽고 넘기면 SDK 가
        # 소비한 뒤라 저장할 것이 남지 않습니다.
        try:
            response = await self._inner.handle_async_request(request)
            try:
                body = await response.aread()
            finally:
                await response.aclose()
        except _NOT_SENT:
            raise
        except BaseException:
            # 요청은 나갔는데 결과를 모릅니다. 청구됐을 수 있어 값을 못 매긴 호출로 세고 뒤 요청을 막습니다.
            self._meter.record(self._role, model, None)
            raise
        self._meter.record(self._role, model, read_usage(body), actual_usd=read_actual_cost(body))
        headers = {name: response.headers[name] for name in _KEEP if name in response.headers}
        key = _key(request)
        self._touched.mark(key, body)
        self._save(key, Reply(response.status_code, headers, body))
        return httpx.Response(response.status_code, headers=headers, content=body)

    async def aclose(self) -> None:
        """안쪽 transport 의 연결 풀까지 닫습니다. 안 닫으면 조건마다 풀이 하나씩 남습니다."""
        await self._inner.aclose()


def _key(request: httpx.Request) -> str:
    return key_of(request.method, request.url.path, request.content)
