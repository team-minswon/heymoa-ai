"""실물 색인의 임베딩 호출도 카세트를 지나는지 봅니다. 재생이면 다시 사지 않습니다."""

from pathlib import Path

import httpx

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.gateway import EmbeddingGateway

_SPEC = load_policies().gateway.embedding


async def _embed(
    mode: Mode, cassette: FileCassette, inner: httpx.AsyncBaseTransport | None, meter: Meter
) -> list[list[float]]:
    transport = build_cassette_transport(mode, cassette, inner, meter=meter)
    async with httpx.AsyncClient(transport=transport) as client:
        models = CassetteRegistry(
            "benchmark",
            "http://gateway.benchmark/v1",
            timeout_seconds=5.0,
            providers=("openai",),
            client=client,
        )
        return await models.embeddings(_SPEC).aembed_documents(["환불 한도"])


async def test_임베딩_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _embed(Mode.RECORD, cassette, EmbeddingGateway(), Meter("e", 1, budget=None))
    gateway = EmbeddingGateway()
    await _embed(Mode.REPLAY, cassette, gateway, Meter("e", 1, budget=None))
    assert gateway.calls == 0


async def test_임베딩_재생은_녹음한_벡터를_돌려준다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    recorded = await _embed(Mode.RECORD, cassette, EmbeddingGateway(), Meter("e", 1, budget=None))
    assert await _embed(Mode.REPLAY, cassette, None, Meter("e", 1, budget=None)) == recorded


async def test_임베딩_호출도_제품_토큰으로_센다(tmp_path: Path) -> None:
    meter = Meter("e", 1, budget=None)
    await _embed(Mode.RECORD, FileCassette(tmp_path), EmbeddingGateway(), meter)
    assert meter.tallies[Role.PRODUCT].input_tokens == 3
