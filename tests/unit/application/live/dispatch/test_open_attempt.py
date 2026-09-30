"""회의당 열린 시도 하나가 곧 겹침 막이입니다.

모델 호출 전에 `STARTED` 를 넣고, 이미 열린 시도가 있으면 그 태스크는 멈춥니다. 열린 시도가
cycle 상한보다 오래됐으면 죽은 태스크의 것이라 회수합니다.
"""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from datetime import timedelta

STALE = timedelta(seconds=LANE.attempt_stale_seconds)


def _open(age: timedelta) -> FakeLiveProgressRepository:
    """다른 태스크가 `age` 전에 연 시도가 있습니다."""
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 0, None)}, now=NOW)
    repository.log.append(replace(_attempt(), started_at=NOW - age))
    return repository


async def test_다른_태스크가_처리_중인_회의는_건드리지_않습니다() -> None:
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns()

    await _service(source=source, runs=runs, repository=_open(timedelta(seconds=5))).tick()

    assert (source.segment_calls, runs.recovery_calls) == ([], [])


async def test_cycle_상한보다_오래된_열린_시도는_회수합니다() -> None:
    """죽은 태스크가 남긴 시도입니다. 서버에 결과를 되묻고 닫습니다."""
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(runs=runs, repository=_open(STALE + timedelta(seconds=1))).tick()

    assert [key for _, key in runs.recovery_calls] == [RUN.to_string()]


class _Raced(FakeLiveProgressRepository):
    """상태를 읽은 뒤 다른 태스크가 먼저 시도를 열었습니다."""

    async def save_started(self, attempt: Attempt) -> bool:
        return False


async def test_시도를_못_열면_모델을_부르지_않습니다() -> None:
    classifier = FakeContextClassifier(_result())

    report = await _service(classifier=classifier, repository=_Raced()).tick()

    assert (classifier.calls, report.notes[0].lock_missed) == ([], True)


class _NothingPending(FakeLiveProgressRepository):
    """밀린 진행이 없어 목록에 없는 회의는 따라가지 않습니다."""

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        return ()


async def test_목록에서_빠진_회의의_열어_둔_시도는_기억하지_않습니다() -> None:
    """결과를 모른 채 열어 둔 시도의 기억이 끝난 회의만큼 쌓이지 않아야 합니다."""
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[LiveUnknownApplyResultError("timeout")])
    service = _service(
        source=source, runs=runs, repository=_NothingPending(), run_keys=_RunKeys(RUN)
    )
    await service.tick()
    source.discoveries = ()

    await service.tick()

    assert not service._left_open
