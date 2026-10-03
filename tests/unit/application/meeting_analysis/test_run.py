from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegion,
    MeetingAnalysisRunDto,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid

OWNER = Tsid(10)
LEASE = datetime(2026, 9, 29, 10, 1, tzinfo=UTC)
RELATION = ArchivedRegion(AnalysisRegion.RELATIONS, Tsid(20), b'{"relations":[]}', None)
EVALUATION = ArchivedRegion(
    AnalysisRegion.EVALUATION, None, None, RegionFailure("FAILED", "실패했습니다.")
)


@pytest.fixture
def accepted() -> MeetingAnalysisRunDto:
    return MeetingAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-1",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        "https://server.test/callback",
        b"input",
        MeetingRunStatus.ACCEPTED,
        None,
        (),
        Tsid(200),
        Tsid(201),
    )


def test_상태_전이는_원래_값을_변경하지_않습니다(accepted: MeetingAnalysisRunDto) -> None:
    running = accepted.start(OWNER, LEASE)
    partial = running.record_region(OWNER, RELATION)
    terminal = partial.record_region(OWNER, EVALUATION)
    assert (
        accepted.status,
        running.results,
        partial.results,
        terminal.status,
        terminal.results,
    ) == (
        MeetingRunStatus.ACCEPTED,
        (),
        (RELATION,),
        MeetingRunStatus.TERMINAL,
        (RELATION, EVALUATION),
    )


def test_영역_도착_순서가_달라도_결과는_같습니다(accepted: MeetingAnalysisRunDto) -> None:
    running = accepted.start(OWNER, LEASE)
    assert running.record_region(OWNER, RELATION).record_region(OWNER, EVALUATION) == (
        running.record_region(OWNER, EVALUATION).record_region(OWNER, RELATION)
    )


def test_중단은_보관한_결과를_보존합니다(accepted: MeetingAnalysisRunDto) -> None:
    partial = accepted.start(OWNER, LEASE).record_region(OWNER, RELATION)
    terminal = partial.interrupt(OWNER)
    assert terminal.results == (
        RELATION,
        ArchivedRegion(
            AnalysisRegion.EVALUATION,
            None,
            None,
            RegionFailure("EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."),
        ),
    )


def test_종결_재전달과_동일_결과_재보관은_멱등입니다(accepted: MeetingAnalysisRunDto) -> None:
    terminal = (
        accepted.start(OWNER, LEASE).record_region(OWNER, RELATION).record_region(OWNER, EVALUATION)
    )
    assert terminal.interrupt(OWNER).record_region(OWNER, RELATION) == terminal


@pytest.mark.parametrize(
    "action", ["start", "overwrite", "late", "owner", "unrequested", "snapshot"]
)
def test_허용하지_않는_변경을_DB_없이_거절합니다(
    accepted: MeetingAnalysisRunDto, action: str
) -> None:
    running = accepted.start(OWNER, LEASE)
    with pytest.raises(MeetingRunConflictError):
        if action == "start":
            running.start(OWNER, LEASE)
        elif action == "overwrite":
            running.record_region(OWNER, RELATION).record_region(
                OWNER, replace(RELATION, version=Tsid(21))
            )
        elif action == "late":
            running.interrupt(OWNER).record_region(OWNER, RELATION)
        elif action == "owner":
            running.record_region(Tsid(99), RELATION)
        elif action == "unrequested":
            replace(accepted, requested=frozenset({AnalysisRegion.RELATIONS})).start(
                OWNER, LEASE
            ).record_region(OWNER, EVALUATION)
        else:
            accepted.require_snapshot(b"changed")


def test_끊긴_실행은_한_번만_처음부터_다시_접수로_돌립니다(accepted: MeetingAnalysisRunDto) -> None:
    partial = accepted.start(OWNER, LEASE).record_region(OWNER, RELATION)

    restarted = partial.restart(OWNER)

    assert (restarted.status, restarted.owner, restarted.results) == (
        MeetingRunStatus.ACCEPTED,
        None,
        (),
    )
    assert restarted.restarted
    again = restarted.start(Tsid(11), LEASE)
    with pytest.raises(MeetingRunConflictError):
        again.restart(Tsid(11))


def test_다른_소유자나_실행_중이_아닌_기록은_다시_돌리지_않습니다(
    accepted: MeetingAnalysisRunDto,
) -> None:
    with pytest.raises(MeetingRunConflictError):
        accepted.start(OWNER, LEASE).restart(Tsid(99))
    with pytest.raises(MeetingRunConflictError):
        accepted.start(OWNER, LEASE).interrupt(OWNER).restart(OWNER)


def test_우리가_끈_실행은_재시작_횟수를_쓰지_않고_접수로_돌립니다(
    accepted: MeetingAnalysisRunDto,
) -> None:
    partial = accepted.start(OWNER, LEASE).record_region(OWNER, RELATION)

    released = partial.release(OWNER)

    assert (released.status, released.owner, released.results, released.restarted) == (
        MeetingRunStatus.ACCEPTED,
        None,
        (),
        False,
    )
    with pytest.raises(MeetingRunConflictError):
        released.release(OWNER)
