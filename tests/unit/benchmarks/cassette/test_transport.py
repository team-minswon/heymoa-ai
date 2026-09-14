from collections.abc import AsyncIterator
from contextlib import suppress
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.ledger import Ledger, Role
from benchmarks.budget.meter import Budget, BudgetExhaustedError, Meter
from benchmarks.budget.pricing import ModelRate, Pricing, UnknownModelError
from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode, Reply
from benchmarks.cassette.transport import Touched, _GatewayTransport, build_cassette_transport

MODEL = "openai/gpt-5.6-luna"
ONE_DOLLAR_BODY = b'{"id":"resp-1","usage":{"input_tokens":1000000}}'


def _pricing(model: str = MODEL) -> Pricing:
    rate = ModelRate(Decimal("1.00"), Decimal("0.10"), Decimal("2.00"), Decimal("1"))
    return Pricing("2026-09-11", "https://example.test/pricing", {model: rate}, "f" * 64)


def _free() -> Meter:
    return Meter("exp-a", 1, budget=None)


def _billed(tmp_path: Path, cap: str, pricing: Pricing | None = None) -> Meter:
    budget = Budget(Decimal(cap), pricing or _pricing(), Ledger(tmp_path / "ledger.jsonl"))
    return Meter("exp-a", 1, budget=budget)


class _Counting(httpx.AsyncBaseTransport):
    """나간 횟수를 셉니다. 재생이 정말로 안 나가는지 보려면 이것이 필요합니다."""

    def __init__(self, body: bytes = b'{"id":"resp-1"}') -> None:
        self.calls = 0
        self._body = body

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(200, headers={"content-type": "application/json"}, content=self._body)


async def _post(transport: httpx.AsyncBaseTransport) -> httpx.Response:
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        return await client.post("/v1/responses", content=b'{"model":"' + MODEL.encode() + b'"}')


async def test_나가는_transport_는_주입한_저장_전략으로_응답을_넘긴다() -> None:
    """녹음과 실황은 저장 전략만 다릅니다. 역할을 플래그로 가르지 않습니다."""
    saved: list[str] = []
    transport = _GatewayTransport(
        _Counting(), Touched(), _free(), Role.PRODUCT, save=lambda key, _reply: saved.append(key)
    )
    await _post(transport)
    assert len(saved) == 1


async def test_녹음한_뒤_재생하면_본문이_같다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _post(build_cassette_transport(Mode.RECORD, cassette, _Counting(), meter=_free()))
    replayed = await _post(build_cassette_transport(Mode.REPLAY, cassette, meter=_free()))
    assert replayed.content == b'{"id":"resp-1"}'


async def test_재생은_밖으로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    inner = _Counting()
    await _post(build_cassette_transport(Mode.RECORD, cassette, inner, meter=_free()))
    await _post(build_cassette_transport(Mode.REPLAY, cassette, meter=_free()))
    assert inner.calls == 1


async def test_녹음이_없으면_재생이_실패한다(tmp_path: Path) -> None:
    with pytest.raises(CassetteMissError):
        await _post(build_cassette_transport(Mode.REPLAY, FileCassette(tmp_path), meter=_free()))


def test_나가야_하는데_안쪽이_없으면_거부한다(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_cassette_transport(Mode.RECORD, FileCassette(tmp_path), meter=_free())


class _Closing(_Counting):
    """닫혔는지 기억합니다. 조건마다 연결 풀이 남는지 보려면 이것이 필요합니다."""

    def __init__(self) -> None:
        super().__init__()
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


async def test_클라이언트를_닫으면_안쪽_transport_도_닫힌다(tmp_path: Path) -> None:
    inner = _Closing()
    await _post(build_cassette_transport(Mode.RECORD, FileCassette(tmp_path), inner, meter=_free()))
    assert inner.closed


async def test_같은_키의_응답이_바뀌면_지문도_바뀐다(tmp_path: Path) -> None:
    """녹음을 덮어써도 지문이 같으면, 다른 답을 읽은 실험이 기록에서 앞 실험과 같아 보입니다."""
    cassette = FileCassette(tmp_path)
    await _post(build_cassette_transport(Mode.RECORD, cassette, _Counting(), meter=_free()))
    first = Touched()
    await _post(build_cassette_transport(Mode.REPLAY, cassette, touched=first, meter=_free()))

    cassette.save(next(iter(first.keys)), Reply(200, {}, b'{"id":"resp-2"}'))
    second = Touched()
    await _post(build_cassette_transport(Mode.REPLAY, cassette, touched=second, meter=_free()))
    assert first.digest() != second.digest()


async def test_실시간은_카세트에_안_남는다(tmp_path: Path) -> None:
    """같은 실험을 다시 돌려도 같은 답이 아닙니다. 남기면 그것이 재생과 구분되지 않습니다."""
    cassette = FileCassette(tmp_path)
    touched = Touched()
    await _post(build_cassette_transport(Mode.LIVE, cassette, _Counting(), touched, meter=_free()))
    assert cassette.find(next(iter(touched.keys))) is None


async def test_잔액이_없으면_녹음이_안_나간다(tmp_path: Path) -> None:
    inner = _Counting()
    meter = _billed(tmp_path, cap="0")
    with suppress(BudgetExhaustedError):
        await _post(
            build_cassette_transport(Mode.RECORD, FileCassette(tmp_path / "c"), inner, meter=meter)
        )
    assert inner.calls == 0


async def test_단가를_모르는_모델은_녹음이_안_나간다(tmp_path: Path) -> None:
    inner = _Counting()
    meter = _billed(tmp_path, cap="5", pricing=_pricing("다른/모델"))
    with suppress(UnknownModelError):
        await _post(
            build_cassette_transport(Mode.RECORD, FileCassette(tmp_path / "c"), inner, meter=meter)
        )
    assert inner.calls == 0


async def test_잔액보다_큰_호출_뒤에는_다음_요청을_안_낸다(tmp_path: Path) -> None:
    inner = _Counting(ONE_DOLLAR_BODY)
    transport = build_cassette_transport(
        Mode.LIVE, FileCassette(tmp_path / "c"), inner, meter=_billed(tmp_path, cap="0.5")
    )
    await _post(transport)
    with suppress(BudgetExhaustedError):
        await _post(transport)
    assert inner.calls == 1


async def test_녹음한_응답을_원장에_적는다(tmp_path: Path) -> None:
    meter = _billed(tmp_path, cap="5")
    inner = _Counting(ONE_DOLLAR_BODY)
    await _post(
        build_cassette_transport(Mode.RECORD, FileCassette(tmp_path / "c"), inner, meter=meter)
    )
    assert Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a") == Decimal("1")


async def test_녹음한_응답의_실비를_원장에_적는다(tmp_path: Path) -> None:
    meter = _billed(tmp_path, cap="5")
    inner = _Counting(b'{"usage":{"input_tokens":10,"cost":0.00046995}}')
    await _post(
        build_cassette_transport(Mode.RECORD, FileCassette(tmp_path / "c"), inner, meter=meter)
    )
    ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
    assert '"actual_usd": "0.00046995"' in ledger


async def test_재생도_녹음_당시_토큰을_센다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _post(
        build_cassette_transport(Mode.RECORD, cassette, _Counting(ONE_DOLLAR_BODY), meter=_free())
    )
    meter = _free()
    await _post(build_cassette_transport(Mode.REPLAY, cassette, meter=meter))
    assert meter.tallies[Role.PRODUCT].input_tokens == 1_000_000


class _BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b'{"id":'
        raise httpx.ReadError("본문을 읽다 끊겼습니다")


class _Interrupted(httpx.AsyncBaseTransport):
    """응답은 시작했는데 본문을 읽다 끊기는 게이트웨이입니다. 요청은 이미 나간 뒤입니다."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_BrokenStream())


async def test_본문을_읽다_끊긴_유료_호출은_뒤_요청을_막는다(tmp_path: Path) -> None:
    meter = _billed(tmp_path, "10")
    transport = build_cassette_transport(
        Mode.RECORD, FileCassette(tmp_path), _Interrupted(), meter=meter
    )
    with suppress(httpx.ReadError):
        await _post(transport)
    assert meter.refusal is not None


class _TimesOutAfterSending(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("응답 헤더를 기다리다 시간이 넘었습니다")


class _FailsBeforeSending(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("게이트웨이에 연결하지 못했습니다")


async def test_보낸_뒤_응답을_기다리다_실패한_유료_호출은_뒤_요청을_막는다(tmp_path: Path) -> None:
    meter = _billed(tmp_path, "10")
    transport = build_cassette_transport(
        Mode.RECORD, FileCassette(tmp_path), _TimesOutAfterSending(), meter=meter
    )
    with suppress(httpx.ReadTimeout):
        await _post(transport)
    assert meter.refusal is not None


async def test_연결도_못_한_호출은_값을_못_매긴_호출로_세지_않는다(tmp_path: Path) -> None:
    meter = _billed(tmp_path, "10")
    transport = build_cassette_transport(
        Mode.RECORD, FileCassette(tmp_path), _FailsBeforeSending(), meter=meter
    )
    with suppress(httpx.ConnectError):
        await _post(transport)
    assert meter.refusal is None
