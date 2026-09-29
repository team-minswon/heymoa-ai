# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
import pytest
from heymoa.domain.value_objects.live_batching import BatchGate


async def test_codec_canonicalization_실패는_retry가_아니라_contract_lane을_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[_snapshot()])
    writer = _ScriptedWriter([ValueError("canonical")])

    await _service(runs=runs, writer=writer, repository=repository).tick()

    assert repository.attempts == {}
    assert repository.commits == []
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_classifier_contract_실패는_retry가_아니라_lane을_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    classifier = _ScriptedClassifier([LiveContractError("snapshot invariant")])

    report = await _service(classifier=classifier, repository=repository).tick()

    assert repository.attempts == {}
    assert repository.commits == []
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_classifier_인증_실패는_lane을_BLOCKED_AUTH로_세웁니다() -> None:
    """**다시 불러도 같은 답입니다.** 안 세우면 poll 간격으로 유료 호출이 영원히 나갑니다."""
    repository = FakeLiveProgressRepository()
    classifier = _ScriptedClassifier([LiveAuthError("model credential rejected")])

    await _service(classifier=classifier, repository=repository).tick()

    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_AUTH  # type: ignore[union-attr]


async def test_classifier_예상밖_실패는_durable_상태를_바꾸지_않습니다() -> None:
    repository = FakeLiveProgressRepository()
    classifier = _ScriptedClassifier([RuntimeError("classifier bug")])

    report = await _service(classifier=classifier, repository=repository).tick()

    assert repository.progress == {}
    assert repository.attempts == {}
    assert repository.commits == []
    assert report.notes[0].error_type == "RuntimeError"


async def test_recovery_contract_block은_attempt를_보존합니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[LiveContractError("hash mismatch")])

    await _service(runs=runs, repository=repository).tick()

    assert repository.attempts[NOTE] == replace(attempt, republish_count=1)
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_PREPARED_저장_직후_crash는_다음_tick에_GET_first로_복구합니다() -> None:
    repository = _CrashAfterPrepared()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        recoveries=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = FakeContextClassifier(_result())
    service = _service(runs=runs, classifier=classifier, repository=repository)

    with pytest.raises(_Crash):
        await service.tick()
    await service.tick()

    assert len(classifier.calls) == 1
    assert runs.apply_calls == []
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]


async def test_첫_durable_write전_crash는_새_runKey와_classifier를_허용합니다() -> None:
    next_run = parse_tsid("0K9GVJT2C4Q2D")
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot(), _snapshot()],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = _ScriptedClassifier([_Crash(), _result()])
    run_keys = _RunKeys(RUN, next_run)
    service = _service(
        runs=runs,
        classifier=classifier,
        repository=repository,
        run_keys=run_keys,
        clock=_Clock(NOW, NOW, NOW, NOW, COMPLETED),
    )

    with pytest.raises(_Crash):
        await service.tick()
    await service.tick()

    assert repository.commits[0][0].run_key == next_run
    assert classifier.calls == [(_snapshot(), RUN.to_string()), (_snapshot(), next_run.to_string())]


async def test_PUT_commit_직후_crash는_다음_tick에_GET_first로_복구합니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[_Crash()],
        recoveries=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = FakeContextClassifier(_result())
    service = _service(runs=runs, classifier=classifier, repository=repository)

    with pytest.raises(_Crash):
        await service.tick()
    await service.tick()

    assert len(classifier.calls) == 1
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]


async def test_cancellation은_retry로_바꾸지_않고_전파합니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[_snapshot()])
    classifier = _ScriptedClassifier([asyncio.CancelledError()])

    with pytest.raises(asyncio.CancelledError):
        await _service(runs=runs, classifier=classifier, repository=repository).tick()

    assert repository.attempts == {}
    assert repository.commits == []


async def test_종료_backlog는_tick마다_평시_batch_하나씩_처리합니다() -> None:
    service, runs, repository, source = _backlog_scenario()

    first = await service.tick()
    assert len(runs.apply_calls) == 1
    assert (await repository.load_progress(NOTE)).watermark_sequence == 2  # type: ignore[union-attr]
    second = await service.tick()
    assert len(runs.apply_calls) == 2
    assert (await repository.load_progress(NOTE)).watermark_sequence == 4  # type: ignore[union-attr]
    third = await service.tick()

    assert len(runs.apply_calls) == 3
    assert (await repository.load_progress(NOTE)).watermark_sequence == 5  # type: ignore[union-attr]
    assert source.segment_calls == [(NOTE, 0), (NOTE, 2), (NOTE, 4)]
    assert [first.notes[0].gate, second.notes[0].gate, third.notes[0].gate] == [
        BatchGate.BACKLOG_PAGE,
        BatchGate.BACKLOG_PAGE,
        BatchGate.BOUNDARY,
    ]


def _backlog_scenario() -> tuple[
    LiveDispatchService,
    _ScriptedRuns,
    FakeLiveProgressRepository,
    _PagingSource,
]:
    segments = tuple(CommittedSegment(SEGMENT, sequence, "가", NOW) for sequence in range(1, 6))
    source = _PagingSource(segments, boundary=5, page_size=2)
    runs = _ScriptedRuns(
        snapshots=_ended_snapshots(),
        applies=[ApplyResult(ApplyStatus.APPLIED)] * 3,
    )
    repository = FakeLiveProgressRepository()
    run_keys = _RunKeys(
        RUN,
        parse_tsid("0K9GVJT2C4Q2D"),
        parse_tsid("0K9GVJT2C4Q2E"),
    )
    return (
        _service(
            source=source,
            runs=runs,
            repository=repository,
            run_keys=run_keys,
            clock=_Clock(*(NOW, NOW, COMPLETED) * 3),
        ),
        runs,
        repository,
        source,
    )


def _ended_snapshots() -> list[LiveSnapshot]:
    return [
        _snapshot(from_sequence, to_sequence, ended=True, max_sequence=5)
        for from_sequence, to_sequence in ((1, 2), (3, 4), (5, 5))
    ]


async def test_회의_둘은_서로를_기다리지_않고_같이_돕니다() -> None:
    """**직렬로 되돌리면 여기서 걸립니다.**

    실시간 lane 에서 뒤쪽 회의가 앞쪽 모델 호출만큼 밀리는 것이 곧 품질입니다. 두 회의가
    같은 barrier 를 지나야 끝나게 두면, 직렬이면 첫 회의가 기다리다 시간을 넘깁니다.
    """
    other = parse_tsid("0K9GVJT2C4Q2B")
    arrived: list[str] = []
    both = anyio.Event()

    class _Barrier(FakeContextClassifier):
        async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
            arrived.append(run_key)
            if len(arrived) == 2:
                both.set()
            await both.wait()
            return self.result

    source = FakeLiveSource(
        (
            _discovery(),
            MeetingDiscovery(other, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: _page(), other: _page_for(other)},
    )
    service = _service(
        source=source,
        classifier=_Barrier(_result()),
        runs=_ScriptedRuns(
            snapshots=[_snapshot(), _snapshot_for(other)],
            applies=[ApplyResult(ApplyStatus.APPLIED), ApplyResult(ApplyStatus.APPLIED)],
        ),
        run_keys=_RunKeys(RUN, parse_tsid("0K9GVJT2C4Q2E")),
        clock=_Clock(NOW, NOW, COMPLETED, NOW, NOW, COMPLETED),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        report = await service.tick()

    # 직렬이면 첫 회의가 둘째를 기다리다 바깥 deadline 에 걸립니다.
    assert [note.error_type for note in report.notes] == [None, None]


async def test_동시_실행_상한을_넘으면_lock_밖에서_기다립니다() -> None:
    """**상한이 없으면 연결 풀이 자기 교착에 빠집니다.**

    회의 하나가 lock 연결을 cycle 내내 쥐므로, 줄은 반드시 lock 을 잡기 전에 서야 합니다.
    상한이 1이면 둘째 회의의 `claim` 이 첫째가 끝나기 전에는 불리지 않습니다.
    """
    other = parse_tsid("0K9GVJT2C4Q2B")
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
            # 상한이 없으면 이 사이에 둘째 회의가 claim 을 지납니다.
            await anyio.sleep(0.05)
            if not released.is_set():
                observed.append(len(claims))
                released.set()
            return self.result

    source = FakeLiveSource(
        (
            _discovery(),
            MeetingDiscovery(other, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: _page(), other: _page_for(other)},
    )
    service = _service(
        source=source,
        classifier=_Slow(_result()),
        running=_WatchingRunning(),
        max_concurrency=1,
        runs=_ScriptedRuns(
            snapshots=[_snapshot(), _snapshot_for(other)],
            applies=[ApplyResult(ApplyStatus.APPLIED), ApplyResult(ApplyStatus.APPLIED)],
        ),
        run_keys=_RunKeys(RUN, parse_tsid("0K9GVJT2C4Q2E")),
        clock=_Clock(NOW, NOW, COMPLETED, NOW, NOW, COMPLETED),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        await service.tick()

    assert observed == [1]


class _DiscoveryFailingSource(FakeLiveSource):
    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error = error

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscovery, ...]:
        raise self.error


async def test_discovery_일시_실패는_WARNING이고_계약_위반만_ERROR입니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """server 배포 중 기동 전 태스크로 라우팅되면 discovery 가 잠깐 실패합니다 (APP-620).

    격리되고 다음 tick 에 회복되는 실패라 ERROR 로 올리면 배포마다 경보가 됩니다.
    """
    with caplog.at_level(logging.WARNING):
        await _service(source=_DiscoveryFailingSource(LiveRetryableError("connect"))).tick()
        await _service(source=_DiscoveryFailingSource(LiveContractError("shape"))).tick()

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
