from pathlib import Path

import httpx
import pytest

from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport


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
        return await client.post("/v1/responses", content=b'{"input":"x"}')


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
