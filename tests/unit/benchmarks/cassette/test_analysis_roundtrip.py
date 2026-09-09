"""제품 분석 경로가 카세트를 지나는지 봅니다.

여기서 도는 것은 `LangGraphAnalyzer` 와 구조화 출력과 Responses API 직렬화 전부입니다.
모델을 감싸지 않고 http 자리를 바꿨으므로 그 층이 하나도 안 빠집니다.

**모델이 낸 답이 맞는지는 여기서 안 봅니다.** 손으로 만든 게이트웨이 응답은 진짜 모양이
아니고, 그것을 맞추려 들면 SDK 직렬화를 우리가 다시 구현하게 됩니다. 카세트가 질 책임은
나간 바이트를 그대로 되돌려주는 것과 키가 흔들리지 않는 것 둘입니다. 제품 경로가 그 바이트로
끝까지 도는지는 record 회차가 실제 게이트웨이를 한 번 부를 때 정해집니다.
"""

import json
from contextlib import suppress
from pathlib import Path

import httpx
import pytest

from benchmarks.assembly import subjects
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import CassetteMissError, FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import to_transcript
from heymoa.domain.exceptions import AnalysisFailedError
from tests.paths import DATASETS

SESSIONS = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions


class _Gateway(httpx.AsyncBaseTransport):
    """같은 요청에 같은 바이트를 내는 게이트웨이입니다. 나간 횟수를 셉니다.

    제품이 `streaming=True` 로 부르므로 SSE 로 답합니다. 응답에 회차마다 달라지는 값을 넣지
    않습니다 — 넣으면 키가 같아도 저장된 바이트가 달라져서 키 안정성을 못 봅니다.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        model = json.loads(request.content).get("model", "x")
        response = {
            "id": "resp-fixed",
            "created_at": 0,
            "model": model,
            "object": "response",
            "status": "completed",
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "output": [],
            "usage": {
                "input_tokens": 100,
                "input_tokens_details": {"cached_tokens": 40},
                "output_tokens": 20,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 120,
            },
        }
        event = {"type": "response.completed", "sequence_number": 1, "response": response}
        stream = f"event: response.completed\ndata: {json.dumps(event)}\n\n".encode()
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream)


def _registry(
    mode: Mode, cassette: FileCassette, inner: httpx.AsyncBaseTransport | None
) -> CassetteRegistry:
    return CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=httpx.AsyncClient(transport=build_cassette_transport(mode, cassette, inner)),
    )


async def _analyze(
    mode: Mode, cassette: FileCassette, inner: httpx.AsyncBaseTransport | None
) -> None:
    """분석을 한 번 태웁니다. 손으로 만든 응답이라 파싱은 실패하고, 그 전까지가 이 파일의 관심입니다."""
    async with subjects(SESSIONS, models=_registry(mode, cassette, inner)) as built:
        with suppress(AnalysisFailedError):
            await built.analyzer.analyze(to_transcript(SESSIONS[0]), run_key="bench")


async def test_분석이_게이트웨이로_나간다(tmp_path: Path) -> None:
    gateway = _Gateway()
    await _analyze(Mode.RECORD, FileCassette(tmp_path), gateway)
    assert gateway.calls > 0


async def test_같은_전사는_같은_키를_쓴다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _analyze(Mode.RECORD, cassette, _Gateway())
    once = cassette.fingerprint()
    await _analyze(Mode.RECORD, cassette, _Gateway())
    assert cassette.fingerprint() == once


async def test_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _analyze(Mode.RECORD, cassette, _Gateway())
    gateway = _Gateway()
    await _analyze(Mode.REPLAY, cassette, gateway)
    assert gateway.calls == 0


async def test_녹음이_없으면_재생이_실패한다(tmp_path: Path) -> None:
    async with subjects(
        SESSIONS, models=_registry(Mode.REPLAY, FileCassette(tmp_path), None)
    ) as built:
        with pytest.raises((CassetteMissError, AnalysisFailedError)):
            await built.analyzer.analyze(to_transcript(SESSIONS[0]), run_key="bench")
