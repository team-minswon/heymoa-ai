import asyncio

import pytest

from heymoa.application.services.meeting_analysis.agenda.meeting_agendas import attempt_unit
from heymoa.infrastructure.llm.capacity import ModelCallCapacity


async def test_중첩_호출도_한_자리로_실행하고_반환합니다() -> None:
    capacity = ModelCallCapacity(1)

    async def nested() -> int:
        async with capacity, capacity:
            return 42

    async with asyncio.timeout(1):
        first = await attempt_unit(nested, 0.1, capacity)
        second = await asyncio.create_task(attempt_unit(nested, 0.1, capacity))

    assert (first, second) == ((42, None), (42, None))


@pytest.mark.parametrize("queued", [False, True])
async def test_대기와_중첩_실행_중_취소가_다음_task의_자리를_남깁니다(queued: bool) -> None:
    capacity = ModelCallCapacity(1)
    entered = asyncio.Event()

    async def wait() -> None:
        async with capacity:
            entered.set()
            await asyncio.Event().wait()

    async with capacity:
        task = asyncio.create_task(attempt_unit(wait, 1, capacity))
        if queued:
            await asyncio.sleep(0)
            task.cancel()
    if not queued:
        await entered.wait()
        task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with asyncio.timeout(1):
        async with capacity:
            result = await attempt_unit(lambda: asyncio.sleep(0, result=42), 0.01)

    assert result == (42, None)
