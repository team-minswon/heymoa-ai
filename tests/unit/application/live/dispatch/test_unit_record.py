"""apply 성공이 표준 단위 행을 남기는가. 그 기록이 cycle 을 못 죽이는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging

from heymoa.application.dto.live_context import TranscriptSegment
from heymoa.application.interfaces.transcript_units import BatchUnit
from tests.factories.policies import LANE
from tests.unit.application.live.dispatch.fix.deadline_helpers import (
    CycleDeadlines,
    OwnCancellation,
)

SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _batched_snapshot() -> ClassificationSnapshot:
    return replace(
        _snapshot(),
        batch=(
            TranscriptSegment(
                segment_id=SEGMENT, sequence=1, text="금요일에 배포합니다", started_at_ms=1500
            ),
        ),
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
            segments=(
                TranscriptSegment(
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


async def test_CHUNK에_밀린_기록을_사유로_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    """**실패가 아니라 사유입니다.** 분석 커터가 정본을 세운 뒤라 안 남기는 것이 맞습니다.

    `unit_record_error_type` 으로 세면 정상 경합이 장애로 보입니다.
    """
    units = _RecordingUnits(superseded=True)
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    with caplog.at_level(logging.INFO):
        await _service(runs=runs, units=units).tick()

    assert "분석 색인이 정본이라" in caplog.text


async def test_CHUNK에_밀린_기록은_실패로_안_셉니다() -> None:
    units = _RecordingUnits(superseded=True)
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units).tick()

    assert report.notes[0].unit_record_error_type is None


async def test_기록의_TimeoutError도_attempt_성공을_안_깨뜨립니다() -> None:
    """**cycle deadline 은 여기로 안 옵니다.**

    deadline 은 scope 안에서 `CancelledError` 로 오고 `fail_after` 가 나갈 때
    `TimeoutError` 로 바뀝니다. 기록 안에서 나는 `TimeoutError` 는 port 자기 것이라
    다른 실패와 같이 접어야 합니다 — 안 그러면 적용에 성공한 cycle 이 실패로 찍힙니다.
    """
    units = _RecordingUnits(TimeoutError("색인이 안 답합니다"))
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_기록의_TimeoutError를_기록_실패로_분류합니다() -> None:
    units = _RecordingUnits(TimeoutError("색인이 안 답합니다"))
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units).tick()

    assert report.notes[0].unit_record_error_type == "TimeoutError"


async def test_기록_중_취소도_기록_실패로_관측됩니다() -> None:
    """**apply 는 성공했는데 행만 유실되는 자리입니다.**

    deadline 이 apply 직후에 떨어지면 기록이 취소되고, 그것이 cycle 밖으로 나가면 보고는
    `PROCESSED` + 기록 실패 없음이 됩니다 — 행이 사라진 것을 아무도 못 봅니다. 기록은
    자기 scope 를 갖고, 거기서 끝난 취소는 기록 실패로 남아야 합니다.
    """
    units = _RecordingUnits(OwnCancellation())
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    report = await _service(runs=runs, units=units, reconcile_deadlines=CycleDeadlines()).tick()

    assert (report.notes[0].attempt_status, report.notes[0].unit_record_error_type) == (
        AttemptStatus.PROCESSED,
        "TimeoutError",
    )


async def test_기록에_자체_상한을_겁니다() -> None:
    """port 가 멈추면 shield 가 cycle 을 붙잡습니다. 상한이 그것을 끊습니다."""
    deadlines = CycleDeadlines()
    runs = _ScriptedRuns(
        snapshots=[_batched_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    await _service(runs=runs, reconcile_deadlines=deadlines).tick()

    assert deadlines.calls == [LANE.unit_record_seconds]
