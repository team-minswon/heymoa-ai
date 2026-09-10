from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.ledger import BudgetExceededError
from benchmarks.budget.meter import Meter
from benchmarks.budget.pricing import SNAPSHOT, load_pricing
from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode, Reply
from benchmarks.cassette.transport import Touched, build_cassette_transport
from heymoa.infrastructure.llm.usage import GatewayUsage


class _Counting(httpx.AsyncBaseTransport):
    """나간 횟수를 셉니다. 재생이 정말로 안 나가는지 보려면 이것이 필요합니다."""

    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=b'{"id":"resp-1"}'
        )


async def _post(transport: httpx.AsyncBaseTransport) -> httpx.Response:
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        return await client.post(
            "/v1/responses", content=b'{"model":"openai/gpt-5.6-luna","input":"x"}'
        )


async def test_녹음한_뒤_재생하면_본문이_같다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _post(build_cassette_transport(Mode.RECORD, cassette, _Counting()))
    replayed = await _post(build_cassette_transport(Mode.REPLAY, cassette))
    assert replayed.content == b'{"id":"resp-1"}'


async def test_재생은_밖으로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    inner = _Counting()
    await _post(build_cassette_transport(Mode.RECORD, cassette, inner))
    await _post(build_cassette_transport(Mode.REPLAY, cassette))
    assert inner.calls == 1


async def test_녹음이_없으면_재생이_실패한다(tmp_path: Path) -> None:
    with pytest.raises(CassetteMissError):
        await _post(build_cassette_transport(Mode.REPLAY, FileCassette(tmp_path)))


async def test_실황은_저장하지_않는다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    empty = cassette.fingerprint()
    await _post(build_cassette_transport(Mode.LIVE, cassette, _Counting()))
    assert cassette.fingerprint() == empty


def test_나가야_하는데_안쪽이_없으면_거부한다(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_cassette_transport(Mode.RECORD, FileCassette(tmp_path))


class _Closing(_Counting):
    """닫혔는지 기억합니다. 조건마다 연결 풀이 남는지 보려면 이것이 필요합니다."""

    def __init__(self) -> None:
        super().__init__()
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


async def test_클라이언트를_닫으면_안쪽_transport_도_닫힌다(tmp_path: Path) -> None:
    inner = _Closing()
    await _post(build_cassette_transport(Mode.RECORD, FileCassette(tmp_path), inner))
    assert inner.closed


async def test_같은_키의_응답이_바뀌면_지문도_바뀐다(tmp_path: Path) -> None:
    """녹음을 덮어써도 지문이 같으면, 다른 답을 읽은 실험이 기록에서 앞 실험과 같아 보입니다."""
    cassette = FileCassette(tmp_path)
    await _post(build_cassette_transport(Mode.RECORD, cassette, _Counting()))
    first = Touched()
    await _post(build_cassette_transport(Mode.REPLAY, cassette, touched=first))

    cassette.save(next(iter(first.keys)), Reply(200, {}, b'{"id":"resp-2"}'))
    second = Touched()
    await _post(build_cassette_transport(Mode.REPLAY, cassette, touched=second))
    assert first.digest() != second.digest()


async def test_실시간은_카세트에_안_남는다(tmp_path: Path) -> None:
    """같은 실험을 다시 돌려도 같은 답이 아닙니다. 남기면 그것이 재생과 구분되지 않습니다."""
    cassette = FileCassette(tmp_path)
    touched = Touched()
    await _post(build_cassette_transport(Mode.LIVE, cassette, _Counting(), touched))
    assert cassette.find(next(iter(touched.keys))) is None


async def test_상한을_채우면_밖으로_안_나간다(tmp_path: Path) -> None:
    meter = Meter(load_pricing(SNAPSHOT), cap_usd=Decimal("0.01"))
    meter.record("openai/gpt-5.6-luna", GatewayUsage(input_tokens=1_000_000))
    inner = _Counting()
    with pytest.raises(BudgetExceededError):
        await _post(
            build_cassette_transport(Mode.RECORD, FileCassette(tmp_path), inner, meter=meter)
        )
    assert inner.calls == 0
