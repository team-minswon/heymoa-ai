"""제품 실시간 분류 경로가 카세트를 지나는지 봅니다.

여기서 도는 것은 제품 분류기와 구조화 출력과 Responses API 직렬화 전부입니다.
모델을 감싸지 않고 http 자리를 바꿨으므로 그 층이 하나도 안 빠집니다.

**모델이 낸 답이 맞는지는 여기서 안 봅니다.** 손으로 만든 게이트웨이 응답은 진짜 모양이
아니고, 그것을 맞추려 들면 SDK 직렬화를 우리가 다시 구현하게 됩니다. 카세트가 질 책임은
나간 바이트를 그대로 되돌려주는 것과 키가 바뀌지 않는 것 둘입니다. 제품 경로가 그 바이트로
끝까지 도는지는 record 실험이 실제 게이트웨이를 한 번 부를 때 정해집니다.
"""

from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import httpx
import pytest

from benchmarks.assembly import Subjects, subjects
from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.server.responses import note_id_of
from heymoa.application.interfaces.live.errors import LiveRetryableError
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import SseGateway

SESSIONS = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions


def _registry(
    mode: Mode, cassette: FileCassette, inner: httpx.AsyncBaseTransport | None, meter: Meter
) -> CassetteRegistry:
    return CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=httpx.AsyncClient(
            transport=build_cassette_transport(mode, cassette, inner, meter=meter)
        ),
    )


async def _classify_first_batch(built: Subjects) -> None:
    snapshot = await built.live_runs.load_snapshot(
        note_id_of(SESSIONS[0]), from_sequence=1, to_sequence=2
    )
    await built.classifier.classify(built.shortlist.mirror(snapshot), run_key="bench")


async def _classify(
    mode: Mode,
    cassette: FileCassette,
    inner: httpx.AsyncBaseTransport | None,
    meter: Meter | None = None,
) -> None:
    """분류를 한 번 태웁니다. 손으로 만든 응답이라 파싱은 실패하고, 그 전까지가 이 파일의 관심입니다."""
    models = _registry(mode, cassette, inner, meter or Meter("bench", 1, budget=None))
    async with subjects(SESSIONS, models=models) as built:
        with suppress(LiveRetryableError):
            await _classify_first_batch(built)


def _causes(error: BaseException) -> Iterator[BaseException]:
    current: BaseException | None = error
    while current is not None:
        yield current
        current = current.__cause__ or current.__context__


async def test_분류가_게이트웨이로_나간다(tmp_path: Path) -> None:
    gateway = SseGateway()
    await _classify(Mode.RECORD, FileCassette(tmp_path), gateway)
    assert gateway.calls > 0


async def test_같은_스냅숏은_같은_키를_쓴다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _classify(Mode.RECORD, cassette, SseGateway())
    once = cassette.fingerprint()
    await _classify(Mode.RECORD, cassette, SseGateway())
    assert cassette.fingerprint() == once


async def test_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _classify(Mode.RECORD, cassette, SseGateway())
    gateway = SseGateway()
    await _classify(Mode.REPLAY, cassette, gateway)
    assert gateway.calls == 0


async def test_녹음이_없으면_재생이_실패한다(tmp_path: Path) -> None:
    models = _registry(Mode.REPLAY, FileCassette(tmp_path), None, Meter("bench", 1, budget=None))
    async with subjects(SESSIONS, models=models) as built:
        with pytest.raises(LiveRetryableError) as raised:
            await _classify_first_batch(built)
    assert any(isinstance(cause, CassetteMissError) for cause in _causes(raised.value))


async def test_분류_녹음이_제품_토큰을_센다(tmp_path: Path) -> None:
    meter = Meter("bench", 1, budget=None)
    await _classify(Mode.RECORD, FileCassette(tmp_path), SseGateway(), meter)
    assert meter.tallies[Role.PRODUCT].input_tokens > 0
