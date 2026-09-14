"""제품 분석 경로가 카세트를 지나는지 봅니다.

여기서 도는 것은 `LangGraphAnalyzer` 와 구조화 출력과 Responses API 직렬화 전부입니다.
모델을 감싸지 않고 http 자리를 바꿨으므로 그 층이 하나도 안 빠집니다.

**모델이 낸 답이 맞는지는 여기서 안 봅니다.** 손으로 만든 게이트웨이 응답은 진짜 모양이
아니고, 그것을 맞추려 들면 SDK 직렬화를 우리가 다시 구현하게 됩니다. 카세트가 질 책임은
나간 바이트를 그대로 되돌려주는 것과 키가 바꾸리지 않는 것 둘입니다. 제품 경로가 그 바이트로
끝까지 도는지는 record 실험이 실제 게이트웨이를 한 번 부를 때 정해집니다.
"""

from contextlib import suppress
from pathlib import Path

import httpx
import pytest

from benchmarks.assembly import subjects
from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import to_transcript
from heymoa.domain.exceptions import AnalysisFailedError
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


async def _analyze(
    mode: Mode,
    cassette: FileCassette,
    inner: httpx.AsyncBaseTransport | None,
    meter: Meter | None = None,
) -> None:
    """분석을 한 번 태웁니다. 손으로 만든 응답이라 파싱은 실패하고, 그 전까지가 이 파일의 관심입니다."""
    models = _registry(mode, cassette, inner, meter or Meter("bench", 1, budget=None))
    async with subjects(SESSIONS, models=models) as built:
        with suppress(AnalysisFailedError):
            await built.analyzer.analyze(to_transcript(SESSIONS[0]), run_key="bench")


async def test_분석이_게이트웨이로_나간다(tmp_path: Path) -> None:
    gateway = SseGateway()
    await _analyze(Mode.RECORD, FileCassette(tmp_path), gateway)
    assert gateway.calls > 0


async def test_같은_전사는_같은_키를_쓴다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _analyze(Mode.RECORD, cassette, SseGateway())
    once = cassette.fingerprint()
    await _analyze(Mode.RECORD, cassette, SseGateway())
    assert cassette.fingerprint() == once


async def test_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _analyze(Mode.RECORD, cassette, SseGateway())
    gateway = SseGateway()
    await _analyze(Mode.REPLAY, cassette, gateway)
    assert gateway.calls == 0


async def test_녹음이_없으면_재생이_실패한다(tmp_path: Path) -> None:
    models = _registry(Mode.REPLAY, FileCassette(tmp_path), None, Meter("bench", 1, budget=None))
    async with subjects(SESSIONS, models=models) as built:
        with pytest.raises((CassetteMissError, AnalysisFailedError)):
            await built.analyzer.analyze(to_transcript(SESSIONS[0]), run_key="bench")


async def test_분석_녹음이_제품_토큰을_센다(tmp_path: Path) -> None:
    meter = Meter("bench", 1, budget=None)
    await _analyze(Mode.RECORD, FileCassette(tmp_path), SseGateway(), meter)
    assert meter.tallies[Role.PRODUCT].input_tokens > 0
