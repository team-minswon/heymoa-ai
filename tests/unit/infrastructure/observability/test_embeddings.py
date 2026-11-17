"""임베딩 계측 — 재는 것이 본 기능을 끊으면 안 됩니다.

**호출 자리가 넷인데 하나도 안 세고 있었습니다.** 실시간 질의·후보, chat 검색, 분석 색인.
전부 과금되는데 운영에서 아무도 못 봤습니다.
"""

import asyncio
from typing import Any

import pytest

from heymoa.infrastructure.observability.model.embeddings import MeasuredEmbeddings


class _Recorder:
    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    def record(self, **fields: Any) -> None:
        self.seen.append(fields)


class _Inner:
    def __init__(self, *, fails: BaseException | None = None) -> None:
        self._fails = fails

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        if self._fails is not None:
            raise self._fails
        return [[1.0] for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        if self._fails is not None:
            raise self._fails
        return [1.0]


def _wrapped(inner: _Inner, recorder: _Recorder) -> MeasuredEmbeddings:
    ticks = iter([0.0, 0.25, 0.0, 0.5])
    return MeasuredEmbeddings(
        inner,
        model="text-embedding-3-small",
        size_of=lambda text: len(text.split()),
        use=recorder,
        monotonic=lambda: next(ticks),
    )


async def test_문서_임베딩의_텍스트_수를_센다() -> None:
    recorder = _Recorder()

    await _wrapped(_Inner(), recorder).aembed_documents(["하나 둘", "셋"])

    assert recorder.seen[0]["texts"] == 2


async def test_과금_단위와_같은_인코더로_토큰을_센다() -> None:
    """클라이언트가 provider usage 를 안 돌려줍니다. 우리가 세지 않으면 아무도 못 셉니다."""
    recorder = _Recorder()

    await _wrapped(_Inner(), recorder).aembed_documents(["하나 둘", "셋"])

    assert recorder.seen[0]["tokens"] == 3


async def test_질의와_문서를_갈라_센다() -> None:
    """cycle 이 기다리는 것은 질의뿐입니다. 합쳐 세면 deadline 판정이 실제보다 나빠집니다."""
    recorder = _Recorder()

    await _wrapped(_Inner(), recorder).aembed_query("하나")

    assert recorder.seen[0]["kind"] == "query"


async def test_실패해도_남기고_예외는_그대로_올린다() -> None:
    recorder = _Recorder()
    wrapped = _wrapped(_Inner(fails=RuntimeError("끊김")), recorder)

    with pytest.raises(RuntimeError):
        await wrapped.aembed_query("하나")

    assert recorder.seen[0]["outcome"] == "error"


async def test_세다_터져도_임베딩을_죽이지_않는다() -> None:
    """계측이 본 기능을 끊으면 안 됩니다."""

    def broken(_: str) -> int:
        raise ValueError("셀 수 없습니다")

    recorder = _Recorder()
    wrapped = MeasuredEmbeddings(_Inner(), model="m", size_of=broken, use=recorder)

    assert await wrapped.aembed_query("하나") == [1.0]


async def test_취소된_호출을_성공으로_세지_않는다() -> None:
    """**deadline 이 끊은 호출이 성공 카운터를 올리면 지표가 거짓말을 합니다.**

    `CancelledError` 는 `Exception` 이 아니라 `BaseException` 이라 실패를 잡는 쪽으로 쓰면
    빠져나갑니다.
    """
    recorder = _Recorder()
    wrapped = _wrapped(_Inner(fails=asyncio.CancelledError()), recorder)

    with pytest.raises(asyncio.CancelledError):
        await wrapped.aembed_query("하나")

    assert recorder.seen[0]["outcome"] == "cancelled"
