from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.job import ProjectFailure, ProjectPurpose
from heymoa.application.dto.project_analysis.run import (
    ArchivedProjectResult,
    ProjectRun,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid


@pytest.fixture
def accepted() -> ProjectRun:
    return ProjectRun(
        Tsid(1),
        Tsid(2),
        "input-1",
        ProjectPurpose.COMPARISON,
        Tsid(3),
        Tsid(4),
        "http://server/callback",
        None,
        b"snapshot",
        ProjectRunStatus.ACCEPTED,
        None,
        None,
    )


def success() -> ArchivedProjectResult:
    return ArchivedProjectResult(Tsid(5), b'{"kind":"FUTURE_KIND","definitionVersion":7}', None)


def test_종결_결과의_재기록은_같은_버전과_바이트만_허용합니다(accepted: ProjectRun) -> None:
    terminal = accepted.start(Tsid(6)).record_result(Tsid(6), success())
    assert terminal.record_result(Tsid(6), success()) is terminal
    with pytest.raises(ProjectRunConflictError):
        terminal.record_result(Tsid(6), replace(success(), body=b"other"))


def test_늦은_중단이_이미_보관한_성공을_바꾸지_않습니다(accepted: ProjectRun) -> None:
    terminal = accepted.start(Tsid(6)).record_result(Tsid(6), success())
    assert terminal.interrupt(Tsid(6)) is terminal


def test_미완료_실행은_실패로_종결하며_재시작하지_않습니다(accepted: ProjectRun) -> None:
    terminal = accepted.start(Tsid(6)).interrupt(Tsid(6))
    assert terminal.result is not None and terminal.result.failure is not None
    assert terminal.result.failure.code == "EXECUTION_INTERRUPTED"
    with pytest.raises(ProjectRunConflictError):
        terminal.start(Tsid(7))


@pytest.mark.parametrize("operation", ["save", "interrupt"])
def test_다른_소유자가_기록을_덮지_못합니다(accepted: ProjectRun, operation: str) -> None:
    run = accepted.start(Tsid(6))
    with pytest.raises(ProjectRunConflictError):
        if operation == "save":
            run.record_result(Tsid(7), success())
        else:
            run.interrupt(Tsid(7))


@pytest.mark.parametrize("invalid", ["running-result", "terminal-empty", "accepted-owner"])
def test_잘못된_저장_상태를_정상_실행으로_복원하지_않습니다(
    accepted: ProjectRun, invalid: str
) -> None:
    with pytest.raises(ValueError):
        if invalid == "running-result":
            replace(accepted, status=ProjectRunStatus.RUNNING, owner=Tsid(6), result=success())
        elif invalid == "terminal-empty":
            replace(accepted, status=ProjectRunStatus.TERMINAL, owner=Tsid(6))
        else:
            replace(accepted, owner=Tsid(6))


@pytest.mark.parametrize("different", ["project", "note", "purpose", "unfinished"])
def test_이전_실행은_같은_범위의_종결_실행만_허용합니다(
    accepted: ProjectRun, different: str
) -> None:
    previous = accepted.start(Tsid(6)).record_result(Tsid(6), success())
    request = replace(accepted, request_id=Tsid(8), run_id=Tsid(9), previous_run_id=previous.run_id)
    if different == "project":
        request = replace(request, project_id=Tsid(10))
    elif different == "note":
        request = replace(request, note_id=Tsid(10))
    elif different == "purpose":
        request = replace(request, purpose=ProjectPurpose.CONCEPT_SUMMARY, note_id=None)
    else:
        previous = accepted.start(Tsid(6))
    with pytest.raises(ProjectRunConflictError):
        request.require_previous(previous)


def test_새_요청은_바뀐_입력으로_같은_목적을_재생성할_수_있습니다(accepted: ProjectRun) -> None:
    previous = accepted.start(Tsid(6)).interrupt(Tsid(6))
    request = replace(
        accepted,
        request_id=Tsid(8),
        run_id=Tsid(9),
        previous_run_id=previous.run_id,
        input_version="input-2",
        snapshot=b"new snapshot",
    )
    request.require_previous(previous)


def test_동일_요청의_바뀐_본문은_충돌입니다(accepted: ProjectRun) -> None:
    with pytest.raises(ProjectRunConflictError):
        accepted.require_snapshot(b"new snapshot")


def test_실패_결과에_성공_본문을_섞지_못합니다() -> None:
    with pytest.raises(ValueError):
        ArchivedProjectResult(Tsid(5), b"body", ProjectFailure("FAILED", "실패"))
