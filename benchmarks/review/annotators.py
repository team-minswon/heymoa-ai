"""앵커 주석 모델 둘의 클라이언트를 세웁니다.

판정자와 같은 조립(`build_judge_model`)을 쓰되 모델마다 연결을 따로 엽니다. 호출은 판정자 검증과 같은 계측을
지나 같은 상한을 나눠 쓰고, 채점 비용과 한 무리로 셉니다. 응답은 녹음하지 않습니다.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Gateway, Touched, build_cassette_transport
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.models.client import build_judge_model
from benchmarks.review.annotation import Annotator
from heymoa.infrastructure.config.settings import LlmSettings

__all__ = ["open_annotators"]


@asynccontextmanager
async def open_annotators(
    models: tuple[str, str],
    *,
    folder: Path,
    timeout_seconds: float,
    meter: Meter,
    gateway: Gateway,
) -> AsyncIterator[tuple[Annotator, Annotator]]:
    """주석 모델마다 따로 연 클라이언트로 주석자 둘을 냅니다.

    Args:
        folder: 검증하는 결과 폴더입니다. 녹음하지 않아 판정자 녹음 자리를 가리키기만 합니다.
    """
    first, second = models
    async with (
        httpx.AsyncClient(transport=_transport(folder, meter, gateway)) as first_client,
        httpx.AsyncClient(transport=_transport(folder, meter, gateway)) as second_client,
    ):
        yield (
            _annotator(first, first_client, timeout_seconds),
            _annotator(second, second_client, timeout_seconds),
        )


def _transport(folder: Path, meter: Meter, gateway: Gateway) -> httpx.AsyncBaseTransport:
    cassette = FileCassette(ExperimentFolder(folder).judge_cassettes)
    return build_cassette_transport(
        Mode.LIVE, cassette, gateway(), Touched(), meter=meter, role=Role.JUDGE
    )


def _annotator(model: str, client: httpx.AsyncClient, timeout_seconds: float) -> Annotator:
    llm = LlmSettings()
    chat = build_judge_model(
        model,
        llm.api_key.get_secret_value() or "benchmark",
        llm.base_url,
        timeout_seconds=timeout_seconds,
        max_retries=0,
        http_async_client=client,
    )
    return Annotator(model, chat)
