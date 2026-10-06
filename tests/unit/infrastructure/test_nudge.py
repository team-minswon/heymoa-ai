import asyncio

from heymoa.application.services.live_dispatch.live_index_service import IndexTickReport
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.nudge import Nudge


async def test_깨우면_주기를_기다리지_않고_깹니다() -> None:
    nudge = Nudge()
    nudge.wake()
    await asyncio.wait_for(nudge.sleep(60), 1)


async def test_한_번_깬_뒤에는_다시_주기만큼_잡니다() -> None:
    nudge = Nudge()
    nudge.wake()
    nudge.wake()
    await nudge.sleep(60)
    sleeping = asyncio.create_task(nudge.sleep(60))
    await asyncio.sleep(0.01)
    assert not sleeping.done()
    sleeping.cancel()


class _Index:
    def __init__(self, indexed: int) -> None:
        self.indexed = indexed

    async def tick(self) -> IndexTickReport:
        return IndexTickReport(indexed_notes=self.indexed)


class _Observer:
    def report_tick(self, report: IndexTickReport) -> None: ...

    def report_failure(self, error: BaseException) -> None: ...


async def _stop(_: float) -> None:
    raise asyncio.CancelledError


async def test_색인한_회의가_있으면_관계를_깨웁니다() -> None:
    wakes: list[None] = []
    worker = LiveIndexWorker(
        _Index(1),
        _Observer(),
        interval_seconds=5,
        sleep=_stop,
        wake_relations=lambda: wakes.append(None),
    )
    try:
        await worker.run()
    except asyncio.CancelledError:
        pass
    assert wakes == [None]


async def test_색인한_회의가_없으면_관계를_깨우지_않습니다() -> None:
    wakes: list[None] = []
    worker = LiveIndexWorker(
        _Index(0),
        _Observer(),
        interval_seconds=5,
        sleep=_stop,
        wake_relations=lambda: wakes.append(None),
    )
    try:
        await worker.run()
    except asyncio.CancelledError:
        pass
    assert wakes == []
