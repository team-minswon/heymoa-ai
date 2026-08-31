"""apply 성공이 표준 단위 행을 남기는가. 그 기록이 cycle 을 못 죽이는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.dto.live_context import TranscriptSegment
from heymoa.application.interfaces.transcript_units import BatchUnit

SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _batched_snapshot() -> ClassificationSnapshot:
    return replace(
        _snapshot(),
        batch=(TranscriptSegment(segment_id=SEGMENT, sequence=1, text="금요일에 배포합니다"),),
    )


async def test_apply가_적용되면_그_구간을_표준_단위로_남깁니다() -> None:
    units = _RecordingUnits()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    await _service(runs=runs, units=units).tick()

    assert units.recorded == [
        BatchUnit(
            note_id=NOTE,
            run_key=RUN.to_string(),
            from_sequence=1,
            to_sequence=1,
            segment_ids=(SEGMENT,),
            text="금요일에 배포합니다",
        )
    ]


async def test_거절된_apply는_표준_단위를_안_남깁니다() -> None:
    """`REJECTED_OUTPUT` 은 attempt 를 끝내지만 server 가 아무것도 안 받은 것입니다."""
    units = _RecordingUnits()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.REJECTED_OUTPUT)]
    )

    await _service(runs=runs, units=units).tick()

    assert units.recorded == []


async def test_기록이_실패해도_attempt는_그대로_처리로_섭니다() -> None:
    units = _RecordingUnits(RuntimeError("색인이 죽었습니다"))
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_기록_실패는_attempt_실패와_갈라_보고합니다() -> None:
    units = _RecordingUnits(RuntimeError("색인이 죽었습니다"))
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units).tick()

    assert (report.notes[0].error_type, report.notes[0].unit_record_error_type) == (
        None,
        "RuntimeError",
    )
