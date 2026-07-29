"""큐가 접수와 실행을 분리하는가. 여기서 실패해도 접수는 계속돼야 합니다."""

import asyncio

from heymoa_ai.analysis.adapters.queue import InProcessQueue
from heymoa_ai.analysis.application.dto import AnalysisJob, JobSegment


def make_job(analysis_id: str) -> AnalysisJob:
    return AnalysisJob(
        analysis_id=analysis_id,
        note_id="01JNOTE000001",
        callback_url="http://server/cb",
        segments=(JobSegment(text="안녕", start_ms=0, end_ms=100),),
    )


async def test_넣은_잡이_핸들러로_간다() -> None:
    done = asyncio.Event()
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)
        done.set()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await queue.enqueue(make_job("01JAAAAAAAAAA"))
    await asyncio.wait_for(done.wait(), timeout=2)
    await queue.stop()

    assert seen == ["01JAAAAAAAAAA"]


async def test_enqueue는_핸들러를_기다리지_않는다() -> None:
    release = asyncio.Event()

    async def handler(job: AnalysisJob) -> None:
        await release.wait()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await asyncio.wait_for(queue.enqueue(make_job("01JAAAAAAAAAA")), timeout=0.5)
    release.set()
    await queue.stop()


async def test_핸들러가_터져도_소비자가_죽지_않는다() -> None:
    seen: list[str] = []
    second = asyncio.Event()

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)
        if job.analysis_id == "01JAAAAAAAAAA":
            raise RuntimeError("boom")
        second.set()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await queue.enqueue(make_job("01JAAAAAAAAAA"))
    await queue.enqueue(make_job("01JBBBBBBBBBB"))
    await asyncio.wait_for(second.wait(), timeout=2)
    await queue.stop()

    assert seen == ["01JAAAAAAAAAA", "01JBBBBBBBBBB"]


async def test_stop은_남은_잡을_처리하고_끝낸다() -> None:
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        await asyncio.sleep(0.05)
        seen.append(job.analysis_id)

    queue = InProcessQueue(handler, workers=2)
    await queue.start()
    for i in range(4):
        await queue.enqueue(make_job(f"01JAAAAAAAAA{i}"))
    await queue.stop()

    assert len(seen) == 4


async def test_처리_중인_analysisId는_다시_받지_않는다() -> None:
    """소비자가 둘이면 같은 요청을 동시에 꺼내 전사를 두 번 분석하게 됩니다."""
    release = asyncio.Event()
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)
        await release.wait()

    queue = InProcessQueue(handler, workers=2)
    await queue.start()
    await queue.enqueue(make_job("01JSAMEAAAAAA"))
    await asyncio.sleep(0.05)
    await queue.enqueue(make_job("01JSAMEAAAAAA"))
    release.set()
    await queue.stop()

    assert seen == ["01JSAMEAAAAAA"]


async def test_끝난_뒤에는_같은_id를_다시_받는다() -> None:
    """워치독 재요청은 받아야 합니다. 캐시가 결과를 다시 보냅니다."""
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await queue.enqueue(make_job("01JSAMEAAAAAA"))
    await queue.stop()

    await queue.start()
    await queue.enqueue(make_job("01JSAMEAAAAAA"))
    await queue.stop()

    assert seen == ["01JSAMEAAAAAA", "01JSAMEAAAAAA"]
