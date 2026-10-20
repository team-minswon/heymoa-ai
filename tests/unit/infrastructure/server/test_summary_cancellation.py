"""턴 종료 시 실행 중이거나 대기 중인 요약 읽기를 정리합니다."""

import asyncio
import gc
import warnings

import httpx
import pytest

from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.infrastructure.server.context_source import HttpContextSource
from tests.factories.chat import NOTE_ID, turn
from tests.unit.infrastructure.server.test_note_summary import SUMMARY, _source


def test_읽기_자리를_기다리던_요약을_닫아도_미실행_coroutine이_남지_않는다() -> None:
    seen: list[httpx.Request] = []

    async def close_waiting() -> None:
        reads = asyncio.Semaphore(1)
        await reads.acquire()
        scoped = TurnScopedContext(_source(SUMMARY, seen), reads)
        waiting = asyncio.create_task(scoped.read_summary(NOTE_ID, turn()))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        await scoped.aclose()
        await asyncio.gather(waiting, return_exceptions=True)
        reads.release()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        asyncio.run(close_waiting())
        gc.collect()

    leaked = [
        str(warning.message)
        for warning in caught
        if "read_summary" in str(warning.message) and "never awaited" in str(warning.message)
    ]
    assert (seen, leaked) == ([], [])


async def test_한_대기자_취소는_다른_대기자의_같은_요약_읽기를_끊지_않는다() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"success": True, "data": SUMMARY, "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        scoped = TurnScopedContext(HttpContextSource(client, "token"), asyncio.Semaphore(1))
        first = asyncio.create_task(scoped.read_summary(NOTE_ID, turn()))
        second = asyncio.create_task(scoped.read_summary(NOTE_ID, turn()))
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
                release.set()
                summary = await second
        finally:
            await scoped.aclose()
            await asyncio.gather(first, second, return_exceptions=True)

    assert (len(seen), summary is not None and "금요일에 배포합니다" in summary.overview) == (
        1,
        True,
    )


async def test_턴을_닫으면_실행_중인_요약_HTTP도_취소한다() -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    release = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return httpx.Response(200, json={"success": True, "data": SUMMARY, "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        scoped = TurnScopedContext(HttpContextSource(client, "token"), asyncio.Semaphore(1))
        pending = asyncio.create_task(scoped.read_summary(NOTE_ID, turn()))
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                await scoped.aclose()
                with pytest.raises(asyncio.CancelledError):
                    await pending
        finally:
            release.set()
            await scoped.aclose()
            await asyncio.gather(pending, return_exceptions=True)

    assert cancelled.is_set()
