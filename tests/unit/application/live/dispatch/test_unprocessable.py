"""더 들어도 안 풀릴 구간을 처리 불가로 닫는가(APP-1482).

닫는 선이 없으면 막힌 구간 하나가 대기 칸을 끝없이 돌고, 서버는 구간이 다 덮이기를 기다려
회의 뒤 분석을 시작하지 못합니다.
"""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from tests.doubles.live_context import UNPROCESSABLE_PAYLOAD

from heymoa.application.interfaces.live.errors import LiveModelBlockedError
from heymoa.application.services.live_dispatch.closing import COVERED, RangeCloser
from heymoa.application.services.live_dispatch.outcomes import AttemptLog
from heymoa.application.services.live_dispatch.reports import DispatchExecutionReport

CLOSING = parse_tsid("0K9GVJT2C4Q2F")
LAST = LANE.close_after_deliveries
"""닫는 선의 배달입니다. 이 배달이 실패하면 닫습니다."""
REPROCESSED = LANE.delivery_limit + 1
"""대기 칸에서 처음 다시 든 배달입니다. 닫는 선보다 앞입니다."""


def _failed(error_type: str = "LiveModelBlockedError") -> DispatchExecutionReport:
    return DispatchExecutionReport(AttemptStatus.FAILED, error_type=error_type)


def _closer(
    runs: _ScriptedRuns | None = None,
    writer: FakeApplyRequestWriter | None = None,
    repository: FakeLiveProgresses | None = None,
) -> RangeCloser:
    repository = repository or FakeLiveProgresses()
    return RangeCloser(
        runs or _ScriptedRuns(applies=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)]),
        writer or FakeApplyRequestWriter(PAYLOAD),
        repository,
        AttemptLog(repository, LANE, _Clock(NOW)),
        LANE,
        _RunKeys(CLOSING),
    )


async def test_닫는_선의_실패는_구간을_변경_없는_요청으로_적습니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)

    await _closer(writer=writer).close_failed(_attempt(delivery_count=LAST), _failed())

    assert writer.unprocessable_calls == [(1, 1)]


async def test_닫는_요청은_새_run_으로_서버에_보냅니다() -> None:
    """실패한 run 은 서버가 이미 거절했을 수 있어 같은 열쇠로 다시 받지 않습니다."""
    runs = _ScriptedRuns(applies=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)])

    await _closer(runs=runs).close_failed(_attempt(delivery_count=LAST), _failed())

    assert runs.apply_calls == [(NOTE, CLOSING.to_string(), UNPROCESSABLE_PAYLOAD)]


async def test_닫은_run_은_처리로_남아_대기_칸을_비웁니다() -> None:
    repository = FakeLiveProgresses()

    await _closer(repository=repository).close_failed(_attempt(delivery_count=LAST), _failed())

    assert (
        repository.find(CLOSING)
        == AttemptDto(CLOSING, NOTE, 1, 1, delivery_count=LAST + 1).as_processed()
    )


async def test_닫으면_처리_불가로_닫았다고_보고합니다() -> None:
    report = await _closer().close_failed(_attempt(delivery_count=LAST), _failed())

    assert (report.attempt_status, report.closed_unprocessable) == (AttemptStatus.PROCESSED, True)


async def test_닫는_선_앞의_실패는_닫지_않습니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)

    await _closer(writer=writer).close_failed(_attempt(delivery_count=REPROCESSED), _failed())

    assert writer.unprocessable_calls == []


def _ended() -> FakeLiveProgresses:
    return FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1)})


async def test_회의가_끝났으면_대기_칸의_실패_한_번에_닫습니다() -> None:
    report = await _closer(repository=_ended()).close_failed(
        _attempt(delivery_count=REPROCESSED), _failed()
    )

    assert report.closed_unprocessable is True


async def test_회의가_끝나도_바로_다시_드는_실패는_닫지_않습니다() -> None:
    report = await _closer(repository=_ended()).close_failed(
        _attempt(delivery_count=LANE.delivery_limit), _failed()
    )

    assert report.closed_unprocessable is False


async def test_서버에_닿지_못한_실패는_닫지_않습니다() -> None:
    """닫는 요청도 같은 서버로 가서 같이 실패합니다. 배달 횟수에도 안 듭니다."""
    report = await _closer().close_failed(
        _attempt(delivery_count=LAST), _failed("LiveRetryableError")
    )

    assert report.closed_unprocessable is False


async def test_lane_을_세운_실패는_닫지_않습니다() -> None:
    blocked = DispatchExecutionReport(
        AttemptStatus.FAILED, LaneStatus.BLOCKED_CONTRACT, error_type="LiveContractError"
    )

    report = await _closer().close_failed(_attempt(delivery_count=LAST), blocked)

    assert report.closed_unprocessable is False


async def test_서버가_닫는_요청을_거절하면_실패로_남습니다() -> None:
    runs = _ScriptedRuns(applies=[ApplyResultDto(ApplyStatus.REJECTED_INVALID)])

    report = await _closer(runs=runs).close_failed(_attempt(delivery_count=LAST), _failed())

    assert (report.attempt_status, report.closed_unprocessable) == (AttemptStatus.FAILED, False)


def _seeded_failures(repository: FakeLiveProgresses, count: int = LAST - 1) -> None:
    """같은 구간을 실패로 든 이력입니다. 기본은 닫는 선 바로 앞까지입니다."""
    keys = ("0K9GVJT2C4Q30", "0K9GVJT2C4Q31", "0K9GVJT2C4Q32", "0K9GVJT2C4Q33", "0K9GVJT2C4Q34")
    repository.log.extend(
        AttemptDto(parse_tsid(keys[index]), NOTE, 1, 1, delivery_count=index + 1).as_failed(
            "LiveModelBlockedError"
        )
        for index in range(count)
    )


async def test_막힌_모델이_닫는_선에서_실패하면_tick_이_구간을_닫습니다() -> None:
    repository = FakeLiveProgresses()
    _seeded_failures(repository)
    runs = _ScriptedRuns(
        snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)]
    )
    classifier = _ScriptedClassifier([LiveModelBlockedError("blocked")])

    report = await _service(
        runs=runs, classifier=classifier, repository=repository, run_keys=_RunKeys(RUN, CLOSING)
    ).tick()

    assert report.notes[0].closed_unprocessable is True


async def test_서버가_거절한_run_도_닫는_선에서_새_run_으로_닫습니다() -> None:
    """`REJECTED_INVALID` 는 같은 구간을 다시 들어도 같은 답이고, 서버의 거절 관문도 이 run 이 풉니다."""
    repository = FakeLiveProgresses()
    _seeded_failures(repository)
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[
            ApplyResultDto(ApplyStatus.REJECTED_INVALID, "CONTEXT_APPLY_INVALID"),
            ApplyResultDto(ApplyStatus.REJECTED_OUTPUT),
        ],
    )

    await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN, CLOSING)).tick()

    assert [key for _, key, _ in runs.apply_calls] == [RUN.to_string(), CLOSING.to_string()]


@pytest.mark.parametrize(
    ("error", "lane"),
    [
        (LiveAuthError("401"), LaneStatus.BLOCKED_AUTH),
        (LiveContractError("schema"), LaneStatus.BLOCKED_CONTRACT),
        (LiveSnapshotStoppedError("gone"), LaneStatus.STOPPED_NOT_FOUND),
    ],
)
async def test_닫는_요청이_lane_을_세우는_실패면_lane_을_세웁니다(
    error: Exception, lane: LaneStatus
) -> None:
    runs = _ScriptedRuns(applies=[error])

    report = await _closer(runs=runs).close_failed(_attempt(delivery_count=LAST), _failed())

    assert report.lane_status is lane


async def test_닫는_요청의_lane_차단은_진행에도_남습니다() -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(applies=[LiveAuthError("401")])

    await _closer(runs=runs, repository=repository).close_failed(
        _attempt(delivery_count=LAST), _failed()
    )

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_AUTH


async def test_스냅숏이_처음_알린_회의_종료도_대기_칸의_실패를_바로_닫습니다() -> None:
    """이번 배달 전에는 경계를 몰랐습니다. 스냅숏이 경계를 먼저 저장하고 닫는 판단이 그것을 봅니다."""
    repository = FakeLiveProgresses()
    _seeded_failures(repository, LANE.delivery_limit)
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)]
    )
    classifier = _ScriptedClassifier([LiveModelBlockedError("blocked")])

    report = await _service(
        runs=runs, classifier=classifier, repository=repository, run_keys=_RunKeys(RUN, CLOSING)
    ).tick()

    assert report.notes[0].closed_unprocessable is True


async def test_응답을_잃은_닫는_시도는_회수가_처리로_닫으면_처리_불가로_알립니다() -> None:
    closing = AttemptDto(
        CLOSING,
        NOTE,
        1,
        1,
        delivery_count=LAST + 1,
        record={"unprocessable": "LiveModelBlockedError"},
    )
    repository = FakeLiveProgresses(attempts={NOTE: closing})
    runs = _ScriptedRuns(recoveries=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)])

    report = await _service(runs=runs, repository=repository).tick()

    assert (report.notes[0].closed_unprocessable, report.notes[0].error_type) == (
        True,
        "LiveModelBlockedError",
    )


class _RacingProgresses(FakeLiveProgresses):
    """첫 실패를 적은 직후에 다른 태스크가 한 tick 을 돌게 합니다."""

    def __init__(self) -> None:
        super().__init__()
        self.other: LiveDispatchService | None = None

    async def update_attempt_failed(self, attempt: AttemptDto, *, advance_watermark: bool) -> None:
        await super().update_attempt_failed(attempt, advance_watermark=advance_watermark)
        other, self.other = self.other, None
        if other is not None:
            await other.tick()


async def test_닫기_전에_다른_태스크가_구간을_처리했으면_닫지_않습니다() -> None:
    """A 가 실패를 적고 닫는 시도를 열기 전에 B 가 같은 구간을 처리하면, 닫으면 처리 구간이 겹치고 경보가 거짓입니다."""
    lane = LANE.model_copy(update={"close_after_deliveries": 1})
    repository = _RacingProgresses()
    runs_a = _ScriptedRuns(snapshots=[TimeoutError("model")])
    runs_b = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)])
    repository.other = _service(
        runs=runs_b, repository=repository, run_keys=_RunKeys(RUN_2), lane=lane
    )
    service_a = _service(
        runs=runs_a, repository=repository, run_keys=_RunKeys(RUN, CLOSING), lane=lane
    )

    report = await service_a.tick()

    assert (report.notes[0].closed_unprocessable, runs_a.apply_calls) == (False, [])


async def test_덮인_구간의_닫는_시도는_덮였다는_사유로_접습니다() -> None:
    lane = LANE.model_copy(update={"close_after_deliveries": 1})
    repository = _RacingProgresses()
    repository.other = _service(
        runs=_ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]),
        repository=repository,
        run_keys=_RunKeys(RUN_2),
        lane=lane,
    )

    await _service(
        runs=_ScriptedRuns(snapshots=[TimeoutError("model")]),
        repository=repository,
        run_keys=_RunKeys(RUN, CLOSING),
        lane=lane,
    ).tick()

    assert repository.find(CLOSING) == AttemptDto(CLOSING, NOTE, 1, 1, delivery_count=2).as_failed(
        COVERED
    )


async def test_닫는_요청의_응답을_잃으면_같은_서비스가_다음_tick_에_바로_되묻습니다() -> None:
    """닫는 run 을 이 인스턴스가 쥐고 있어야 오래되기(stale)를 기다리지 않습니다."""
    repository = FakeLiveProgresses()
    _seeded_failures(repository)
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[LiveUnknownApplyResultError("timeout")],
        recoveries=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT)],
    )
    service = _service(
        runs=runs,
        classifier=_ScriptedClassifier([LiveModelBlockedError("blocked")]),
        repository=repository,
        run_keys=_RunKeys(RUN, CLOSING),
    )

    await service.tick()
    await service.tick()

    assert runs.recovery_calls == [(NOTE, CLOSING.to_string())]


async def test_닫는_요청이_lane_을_세우면_그_실패가_보고의_사유입니다() -> None:
    runs = _ScriptedRuns(applies=[LiveAuthError("401")])

    report = await _closer(runs=runs).close_failed(_attempt(delivery_count=LAST), _failed())

    assert report.error_type == "LiveAuthError"
