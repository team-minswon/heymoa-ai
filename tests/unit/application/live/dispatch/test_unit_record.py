"""apply 성공이 표준 단위 행을 남기는가. 그 기록이 cycle 을 못 죽이는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging

import anyio

from heymoa.application.dto.live import UtteranceDto
from heymoa.application.interfaces.search.transcript_units import BatchUnitDto

SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _batched_snapshot() -> LiveSnapshotDto:
    return replace(
        _snapshot(),
        batch=(
            UtteranceDto(
                segment_id=SEGMENT, sequence=1, text="금요일에 배포합니다", started_at_ms=1500
            ),
        ),
    )


def _applied_runs() -> _ScriptedRuns:
    return _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )


async def test_apply가_적용되면_그_구간을_표준_단위로_남깁니다() -> None:
    units = _RecordingUnits()

    await _service(runs=_applied_runs(), units=units).tick()

    assert units.recorded == [
        BatchUnitDto(
            note_id=NOTE,
            run_key=RUN.to_string(),
            from_sequence=1,
            to_sequence=1,
            segments=(
                UtteranceDto(
                    segment_id=SEGMENT,
                    sequence=1,
                    text="금요일에 배포합니다",
                    started_at_ms=1500,
                ),
            ),
            start_ms=1500,
        )
    ]


async def test_거절된_apply는_표준_단위를_안_남깁니다() -> None:
    units = _RecordingUnits()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResultDto(ApplyStatus.REJECTED_INVALID)]
    )

    await _service(runs=runs, units=units).tick()

    assert units.recorded == []


async def test_기록이_실패해도_시도는_그대로_처리로_섭니다() -> None:
    units = _RecordingUnits(RuntimeError("색인이 죽었습니다"))

    report = await _service(runs=_applied_runs(), units=units).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "RuntimeError",
    )


async def test_기록_실패는_시도_실패와_갈라_보고합니다() -> None:
    units = _RecordingUnits(RuntimeError("색인이 죽었습니다"))

    report = await _service(runs=_applied_runs(), units=units).tick()

    assert (report.notes[0].error_type, report.notes[0].unit_record_error_type) == (
        None,
        "RuntimeError",
    )


async def test_CHUNK에_밀린_기록을_사유로_남기고_실패로_안_셉니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """분석 커터가 정본을 세운 뒤라 안 남기는 것이 맞습니다. 세면 정상 경합이 장애로 보입니다."""
    units = _RecordingUnits(superseded=True)

    with caplog.at_level(logging.INFO):
        report = await _service(runs=_applied_runs(), units=units).tick()

    assert "더 이상 배치 기록이 필요하지 않아" in caplog.text
    assert report.notes[0].unit_record_error_type is None


async def test_기록의_TimeoutError도_기록_실패로_접고_시도_성공을_안_깨뜨립니다() -> None:
    units = _RecordingUnits(TimeoutError("색인이 안 답합니다"))

    report = await _service(runs=_applied_runs(), units=units).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "TimeoutError",
    )


async def test_기록에_자체_상한을_겁니다() -> None:
    """port 가 멈추면 상한이 끊고 기록 실패로 접습니다. 시도는 그대로 섭니다."""

    class _Stuck(_RecordingUnits):
        async def save_batch(self, unit: BatchUnitDto) -> bool:
            await anyio.sleep(1)
            return True

    lane = LANE.model_copy(update={"unit_record_seconds": 0.01})

    report = await _service(runs=_applied_runs(), units=_Stuck(), lane=lane).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "TimeoutError",
    )


def _open_attempt_repository() -> FakeLiveProgresses:
    return FakeLiveProgresses(None, {NOTE: _attempt()})


async def test_회수로_적용을_확인하면_그_구간을_표준_단위로_남깁니다() -> None:
    units = _RecordingUnits()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], recoveries=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    await _service(runs=runs, units=units, repository=_open_attempt_repository()).tick()

    assert [(unit.run_key, unit.segments[0].segment_id) for unit in units.recorded] == [
        (RUN.to_string(), SEGMENT)
    ]


async def test_회수가_거절이면_표준_단위를_안_남깁니다() -> None:
    units = _RecordingUnits()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], recoveries=[ApplyResultDto(ApplyStatus.REJECTED_INVALID)]
    )

    await _service(runs=runs, units=units, repository=_open_attempt_repository()).tick()

    assert units.recorded == []


async def test_회수_뒤_구간을_못_읽어도_시도는_처리로_닫고_실패를_보고합니다() -> None:
    runs = _ScriptedRuns(
        snapshots=[RuntimeError("server 가 답하지 않습니다")],
        recoveries=[ApplyResultDto(ApplyStatus.APPLIED)],
    )

    report = await _service(runs=runs, repository=_open_attempt_repository()).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "RuntimeError",
    )


async def test_회수_뒤_구간_읽기가_늦으면_상한에서_끊고_시도를_닫습니다() -> None:
    class _SlowRuns(_ScriptedRuns):
        async def load_batch_snapshot(
            self, note_id: Tsid, *, from_sequence: int, to_sequence: int
        ) -> LiveSnapshotDto:
            await anyio.sleep(60)
            raise AssertionError("상한에서 끊겨야 합니다")

    runs = _SlowRuns(recoveries=[ApplyResultDto(ApplyStatus.APPLIED)])

    with anyio.fail_after(5):
        report = await _service(runs=runs, repository=_open_attempt_repository()).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "TimeoutError",
    )
