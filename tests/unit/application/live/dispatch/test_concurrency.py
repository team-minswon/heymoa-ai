"""회의들이 한 tick 안에서 어떻게 같이 도는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio

OTHER = parse_tsid("0K9GVJT2C4Q2B")


def _two_meetings() -> FakeLiveSource:
    return FakeLiveSource(
        (
            _discovery(),
            MeetingDiscovery(OTHER, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: _page(), OTHER: _page_for(OTHER)},
    )


def _two_runs() -> _ScriptedRuns:
    return _ScriptedRuns(
        snapshots=[_snapshot(), _snapshot_for(OTHER)],
        applies=[ApplyResult(ApplyStatus.APPLIED), ApplyResult(ApplyStatus.APPLIED)],
    )


async def test_회의_둘은_서로를_기다리지_않고_같이_돕니다() -> None:
    """직렬로 되돌리면 첫 회의가 둘째를 기다리다 바깥 마감에 걸립니다."""
    arrived: list[str] = []
    both = anyio.Event()

    class _Barrier(FakeContextClassifier):
        async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
            arrived.append(run_key)
            if len(arrived) == 2:
                both.set()
            await both.wait()
            return self.result

    service = _service(
        source=_two_meetings(),
        classifier=_Barrier(_result()),
        runs=_two_runs(),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        report = await service.tick()

    assert [note.error_type for note in report.notes] == [None, None]


async def test_동시_실행_상한을_넘으면_lock_밖에서_기다립니다() -> None:
    """회의 하나가 lock 연결을 cycle 내내 쥐므로 줄은 lock 을 잡기 전에 서야 합니다."""
    claims: list[str] = []
    observed: list[int] = []
    released = anyio.Event()

    class _WatchingRunning(Running):
        @asynccontextmanager
        async def claim(self, key: str) -> AsyncIterator[bool]:
            claims.append(key)
            async with super().claim(key) as claimed:
                yield claimed

    class _Slow(FakeContextClassifier):
        async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
            await anyio.sleep(0.05)
            if not released.is_set():
                observed.append(len(claims))
                released.set()
            return self.result

    service = _service(
        source=_two_meetings(),
        classifier=_Slow(_result()),
        running=_WatchingRunning(),
        max_concurrency=1,
        runs=_two_runs(),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        await service.tick()

    assert observed == [1]


async def test_note_예외는_격리되고_다음_note는_처리됩니다() -> None:
    source = _ScriptedSource(
        (
            _discovery(),
            MeetingDiscovery(OTHER, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: RuntimeError("boom"), OTHER: _page_for(OTHER)},
    )
    runs = _ScriptedRuns(
        snapshots=[_snapshot_for(OTHER)], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(source=source, runs=runs, monotonic=_Monotonic(*range(400))).tick()

    by_note = {note.note_id: note for note in report.notes}
    assert by_note[NOTE].error_type == "RuntimeError"
    assert by_note[OTHER].attempt_status is AttemptStatus.PROCESSED


async def test_discovery_일시_실패는_WARNING이고_계약_위반만_ERROR입니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """server 배포 중 잠깐 실패하는 discovery 를 ERROR 로 올리면 배포마다 경보가 됩니다 (APP-620)."""
    with caplog.at_level(logging.WARNING):
        await _service(source=_ScriptedSource(discovery_error=LiveRetryableError("connect"))).tick()
        await _service(source=_ScriptedSource(discovery_error=LiveContractError("shape"))).tick()

    by_message = {record.getMessage(): record.levelno for record in caplog.records}
    assert by_message["실시간 discovery 실패를 격리했습니다: error_type=LiveRetryableError"] == (
        logging.WARNING
    )
    assert (
        by_message[
            "실시간 discovery 계약 위반으로 주기를 중단했습니다: error_type=LiveContractError"
        ]
        == logging.ERROR
    )


async def test_꺼진_lane은_discovery도_저장소도_부르지_않습니다() -> None:
    source = _ScriptedSource(discovery_error=RuntimeError("must not be called"))

    report = await _service(source=source, enabled=False).tick()

    assert report == DispatchTickReport()


from heymoa.application.services.live_dispatch.reports import DispatchTickReport  # noqa: E402
