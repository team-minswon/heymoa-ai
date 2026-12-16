"""앞 맥락은 남긴 줄로 채우고 서버에는 배치와 명제만 묻습니다.

cycle 마다 서버에 40 줄을 다시 묻던 것이 실제 회의 12 개에서 발화의 14.6 배였습니다.
"""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.interfaces.search.transcript_units import BatchUnitDto

LINES = tuple(
    UtteranceDto(SEGMENT, sequence, f"앞 발화 {sequence}", None) for sequence in (1, 2, 3)
)


def _units(*lines: UtteranceDto) -> _RecordingUnits:
    units = _RecordingUnits()
    units.recorded.append(
        BatchUnitDto(NOTE, "run", lines[0].sequence, lines[-1].sequence, lines, 0)
    )
    return units


async def _tick(units: _RecordingUnits) -> tuple[_ScriptedRuns, FakeContextClassifier]:
    runs = _ScriptedRuns(
        snapshots=[_snapshot(4, 4, max_sequence=4)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )
    classifier = FakeContextClassifier(_result())
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, False, 4, None),),
        {
            NOTE: SegmentPageDto(
                NOTE, False, None, (CommittedSegmentDto(SEGMENT, 4, FULL_LINE, NOW),)
            )
        },
    )
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 3, None)})
    await _service(
        source=source, runs=runs, repository=repository, units=units, classifier=classifier
    ).tick()
    return runs, classifier


async def test_남긴_줄이_앞_맥락을_빠짐없이_덮으면_서버에는_배치만_묻습니다() -> None:
    runs, classifier = await _tick(_units(*LINES))

    assert (runs.snapshot_calls, runs.batch_snapshot_calls) == ([], [(NOTE, 4, 4)])
    assert classifier.calls[0][0].window == LINES


async def test_남긴_줄에_빈칸이_있으면_앞_맥락까지_서버에_묻습니다() -> None:
    runs, _ = await _tick(_units(LINES[0], LINES[2]))

    assert (runs.snapshot_calls, runs.batch_snapshot_calls) == ([(NOTE, 4, 4)], [])


async def test_남긴_줄을_못_읽으면_서버에_묻고_cycle_은_돕니다() -> None:
    runs, _ = await _tick(_RecordingUnits(RuntimeError("db")))

    assert runs.snapshot_calls == [(NOTE, 4, 4)]
