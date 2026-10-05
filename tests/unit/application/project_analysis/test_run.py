from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.project_analysis.job import ProjectFailureDto, ProjectPurpose
from heymoa.application.dto.project_analysis.run import (
    ArchivedProjectResultDto,
    ProjectAnalysisRunDto,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid

LEASE = datetime(2026, 9, 29, 10, 1, tzinfo=UTC)


@pytest.fixture
def accepted() -> ProjectAnalysisRunDto:
    return ProjectAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-1",
        ProjectPurpose.CONCEPT_SUMMARY,
        Tsid(3),
        "http://server/callback",
        b"snapshot",
        ProjectRunStatus.ACCEPTED,
        None,
        None,
    )


def success() -> ArchivedProjectResultDto:
    return ArchivedProjectResultDto(Tsid(5), b'{"kind":"FUTURE_KIND","definitionVersion":7}', None)


def test_종결_결과의_재기록은_같은_버전과_바이트만_허용합니다(
    accepted: ProjectAnalysisRunDto,
) -> None:
    terminal = accepted.claim(Tsid(6), LEASE).record_result(Tsid(6), success())
    assert terminal.record_result(Tsid(6), success()) is terminal
    with pytest.raises(ProjectRunConflictError):
        terminal.record_result(Tsid(6), replace(success(), body=b"other"))


def test_늦은_중단이_이미_보관한_성공을_바꾸지_않습니다(accepted: ProjectAnalysisRunDto) -> None:
    terminal = accepted.claim(Tsid(6), LEASE).record_result(Tsid(6), success())
    assert terminal.interrupt(Tsid(6)) is terminal


def test_미완료_실행은_실패로_종결하며_재시작하지_않습니다(accepted: ProjectAnalysisRunDto) -> None:
    terminal = accepted.claim(Tsid(6), LEASE).interrupt(Tsid(6))
    assert terminal.result is not None and terminal.result.failure is not None
    assert terminal.result.failure.code == "EXECUTION_INTERRUPTED"
    with pytest.raises(ProjectRunConflictError):
        terminal.claim(Tsid(7), LEASE)


@pytest.mark.parametrize("operation", ["save", "interrupt"])
def test_다른_소유자가_기록을_덮지_못합니다(
    accepted: ProjectAnalysisRunDto, operation: str
) -> None:
    run = accepted.claim(Tsid(6), LEASE)
    with pytest.raises(ProjectRunConflictError):
        if operation == "save":
            run.record_result(Tsid(7), success())
        else:
            run.interrupt(Tsid(7))


@pytest.mark.parametrize("invalid", ["running-result", "terminal-empty", "accepted-owner"])
def test_잘못된_저장_상태를_정상_실행으로_복원하지_않습니다(
    accepted: ProjectAnalysisRunDto, invalid: str
) -> None:
    with pytest.raises(ValueError):
        if invalid == "running-result":
            replace(accepted, status=ProjectRunStatus.RUNNING, claimed_by=Tsid(6), result=success())
        elif invalid == "terminal-empty":
            replace(accepted, status=ProjectRunStatus.TERMINAL, claimed_by=Tsid(6))
        else:
            replace(accepted, claimed_by=Tsid(6))


def test_동일_요청의_바뀐_본문은_충돌입니다(accepted: ProjectAnalysisRunDto) -> None:
    with pytest.raises(ProjectRunConflictError):
        accepted.require_snapshot(b"new snapshot")


def test_실패_결과에_성공_본문을_섞지_못합니다() -> None:
    with pytest.raises(ValueError):
        ArchivedProjectResultDto(Tsid(5), b"body", ProjectFailureDto("FAILED", "실패"))


NOW_LATE = datetime(2026, 9, 29, 10, 2, tzinfo=UTC)
NOW_EARLY = datetime(2026, 9, 29, 10, 0, tzinfo=UTC)


def test_담당이_남은_실행은_넘겨받지_않습니다(accepted: ProjectAnalysisRunDto) -> None:
    assert accepted.claim(Tsid(6), LEASE).reclaim_expired(NOW_EARLY) is None


def test_끊긴_실행은_처음_한_번만_접수로_돌리고_두_번째는_중단으로_닫습니다(
    accepted: ProjectAnalysisRunDto,
) -> None:
    first = accepted.claim(Tsid(6), LEASE).reclaim_expired(NOW_LATE)

    assert first is not None
    assert (first.status, first.claimed_by, first.claimed_until, first.restarted) == (
        ProjectRunStatus.ACCEPTED,
        None,
        None,
        True,
    )
    second = first.claim(Tsid(7), LEASE).reclaim_expired(NOW_LATE)
    assert second is not None and second.result is not None and second.result.failure is not None
    assert (second.status, second.result.failure.code) == (
        ProjectRunStatus.TERMINAL,
        "EXECUTION_INTERRUPTED",
    )


def test_실행_중이_아니면_그대로입니다(accepted: ProjectAnalysisRunDto) -> None:
    assert accepted.reclaim_expired(NOW_LATE) is accepted
    terminal = accepted.claim(Tsid(6), LEASE).record_result(Tsid(6), success())
    assert terminal.reclaim_expired(NOW_LATE) is terminal


def test_종료로_끊긴_실행은_재시작_횟수를_쓰지_않고_접수로_되돌립니다(
    accepted: ProjectAnalysisRunDto,
) -> None:
    released = accepted.claim(Tsid(6), LEASE).unclaim(Tsid(6))

    assert (released.status, released.claimed_by, released.restarted) == (
        ProjectRunStatus.ACCEPTED,
        None,
        False,
    )
    with pytest.raises(ProjectRunConflictError):
        released.unclaim(Tsid(6))


def test_다른_소유자는_접수로_되돌리지_못합니다(accepted: ProjectAnalysisRunDto) -> None:
    with pytest.raises(ProjectRunConflictError):
        accepted.claim(Tsid(6), LEASE).unclaim(Tsid(7))


def test_만료된_담당이라도_자기_소유면_기한을_늘립니다(accepted: ProjectAnalysisRunDto) -> None:
    running = accepted.claim(Tsid(10), LEASE)
    later = LEASE.replace(minute=5)

    assert running.renew_claim(Tsid(10), later).claimed_until == later


@pytest.mark.parametrize(
    ("run", "owner"),
    [
        (lambda a: a.claim(Tsid(10), LEASE), Tsid(11)),
        (lambda a: a, Tsid(10)),
    ],
    ids=["다른_소유자", "접수"],
)
def test_다른_소유자나_실행_중이_아닌_기록은_기한을_늘리지_못합니다(
    accepted: ProjectAnalysisRunDto, run: object, owner: Tsid
) -> None:
    with pytest.raises(ProjectRunConflictError):
        run(accepted).renew_claim(owner, LEASE)  # type: ignore[operator]


def test_자기가_종결한_실행의_갱신은_그대로_둡니다(accepted: ProjectAnalysisRunDto) -> None:
    """결과를 보내는 사이 갱신이 돌아도 소유권을 잃은 것이 아닙니다. 충돌로 보면 callback 이 취소됩니다."""
    terminal = accepted.claim(Tsid(10), LEASE).record_result(Tsid(10), success())

    assert terminal.renew_claim(Tsid(10), LEASE.replace(minute=9)) == terminal
