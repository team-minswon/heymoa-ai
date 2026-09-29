"""무엇을 들고, 대기 칸을 어떻게 다시 드는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from datetime import timedelta

from heymoa.domain.value_objects.live_dispatch import DeliveryPhase


async def test_서버가_run_을_처리_중이라고_하면_새_시도를_만들지_않고_기다립니다() -> None:
    """새 run 으로 같은 구간을 들면 서버의 옛 run 이 끝날 때 두 번 반영됩니다."""
    repository = FakeLiveProgressRepository(attempts={NOTE: _attempt()})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)])
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})

    report = await _service(runs=runs, repository=repository, source=source).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.STARTED,
        "IN_PROGRESS",
    )
    assert repository.find(RUN) == _attempt()
    assert source.segment_calls == []


async def test_재처리_단계의_시도는_보고에_그_단계가_실립니다() -> None:
    repository = FakeLiveProgressRepository()
    for key in (RUN, RUN_2, parse_tsid("0K9GVJT2C4Q2F")):
        repository.log.append(Attempt(key, NOTE, 1, 1).as_failed("TimeoutError"))
    repository.progress[NOTE] = LiveProgress(NOTE, 0, None)
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    report = await _service(
        runs=runs, repository=repository, run_keys=_RunKeys(parse_tsid("0K9GVJT2C4Q2G"))
    ).tick()

    assert report.notes[0].delivery is DeliveryPhase.REPROCESS


async def test_새_대기_칸이_덮는_옛_대기_칸은_닫힙니다() -> None:
    old = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed("TimeoutError", next_attempt_at=NOW)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.log.append(old)
    newer = Attempt(RUN_2, NOTE, 1, 2, delivery_count=4)
    repository.progress[NOTE] = LiveProgress(NOTE, 1, 2)
    await repository.save_started(newer)

    await repository.record_failed(
        newer.as_failed("TimeoutError", next_attempt_at=NOW + timedelta(minutes=4)),
        advance_watermark=True,
    )

    assert repository.find(RUN).next_attempt_at is None  # type: ignore[union-attr]
