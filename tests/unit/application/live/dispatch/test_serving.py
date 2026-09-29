"""워커가 사는 동안 tick 이 느린 회의를 기다리지 않는가.

tick 이 모든 회의를 기다리면 가장 느린 cycle 이 tick 길이가 되어, 빠른 회의도 그만큼 늦게 다시 듭니다.
"""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import asyncio

import anyio


class _Held(FakeContextClassifier):
    """놓아 줄 때까지 모델 호출이 끝나지 않습니다."""

    def __init__(self) -> None:
        super().__init__(_result())
        self.release = anyio.Event()

    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        await self.release.wait()
        return self.result


async def test_느린_회의가_끝나기_전에_tick_이_돌아옵니다() -> None:
    classifier = _Held()
    service = _service(classifier=classifier)

    with anyio.fail_after(5):
        async with service.serving():
            report = await service.tick()
            classifier.release.set()

    assert report.notes == ()


async def test_처리_중인_회의는_다음_tick_이_다시_띄우지_않습니다() -> None:
    classifier = _Held()
    service = _service(classifier=classifier)

    with anyio.fail_after(5):
        async with service.serving():
            await service.tick()
            await anyio.wait_all_tasks_blocked()
            await service.tick()
            await anyio.wait_all_tasks_blocked()
            classifier.release.set()

    assert len(classifier.calls) == 1


async def test_끝난_회의의_보고는_다음_tick_이_돌려줍니다() -> None:
    classifier = _Held()
    service = _service(classifier=classifier)

    with anyio.fail_after(5):
        async with service.serving():
            await service.tick()
            classifier.release.set()
            await anyio.wait_all_tasks_blocked()
            report = await service.tick()

    assert [note.attempt_status for note in report.notes] == [AttemptStatus.PROCESSED]


async def test_안에서_새어_나온_취소는_자리를_닫지_않습니다() -> None:
    """자리가 닫히면 워커의 다른 회의가 모두 끊깁니다. 그 회의의 오류로 보고되고 자리는 남습니다."""
    service = _service(classifier=_ScriptedClassifier([asyncio.CancelledError()]))

    with anyio.fail_after(5):
        async with service.serving():
            await service.tick()
            await anyio.wait_all_tasks_blocked()
            report = await service.tick()

    assert [note.error_type for note in report.notes] == ["CancelledError"]
