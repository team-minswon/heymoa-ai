import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from hashlib import sha256
from typing import Any

import anyio
import pytest
from sqlalchemy import delete, event, update
from sqlalchemy.orm import Session, sessionmaker

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectAnalysisRequestDto,
    ProjectFailureDto,
    ProjectPurpose,
    ProjectSuccessDto,
)
from heymoa.application.dto.project_analysis.run import ProjectRunConflictError, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.project_analysis_run_dao import ProjectAnalysisRunDao
from heymoa.infrastructure.persistence.runs.project_archive import input_version
from heymoa.infrastructure.persistence.runs.records import ProjectRunRecord
from tests.doubles.database import database_for
from tests.doubles.run_claims import claim, reclaim_expired, unclaim
from tests.unit.application.project_analysis import test_references as references

snapshot = references.snapshot
inputs = references.inputs
OWNER = Tsid(901)
LEASE = 60.0


@pytest.fixture
def database(schema: str) -> Iterator[TransactionRunner]:
    made = database_for(schema)
    yield made
    made.engine.dispose()


@pytest.fixture
def factory(database: TransactionRunner) -> Iterator[Callable[[], Session]]:
    """시험이 행을 직접 넣고 보는 세션입니다. 끝나면 실행 행을 지웁니다."""
    sessions = sessionmaker(database.engine)
    yield sessions
    with sessions() as session, session.begin():
        session.execute(delete(ProjectRunRecord))


@pytest.fixture
def job(inputs: ProjectInputDto) -> ProjectAnalysisJobDto:
    return ProjectAnalysisJobDto(
        ProjectAnalysisRequestDto(
            new_tsid(),
            ProjectPurpose.CONCEPT_SUMMARY,
            inputs,
            CallbackTarget("https://server.test/callback", "private-token"),
        ),
        new_tsid(),
        input_version(inputs),
    )


def success() -> ProjectSuccessDto:
    return ProjectSuccessDto(Tsid(902), ProjectSummaryDto((), "원본 기준", "근거 부족"))


async def test_동시_접수는_첫_실행으로_수렴합니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    results = []

    async def accept(value: ProjectAnalysisJobDto) -> None:
        results.append(await runs.get_or_create(value))

    async with anyio.create_task_group() as group:
        group.start_soon(accept, job)
        group.start_soon(accept, replace(job, run_id=new_tsid()))
    assert results[0] == results[1]


@pytest.mark.parametrize("change", ["input", "callback"])
async def test_동일_요청의_다른_내용은_충돌입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, change: str
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    request = job.request
    if change == "input":
        request = replace(
            request,
            inputs=replace(
                request.inputs, project=replace(request.inputs.project, description="변경")
            ),
        )
    else:
        request = replace(request, callback=CallbackTarget("https://server.test/other", None))
    with pytest.raises(ProjectRunConflictError):
        await runs.get_or_create(
            replace(job, request=request, input_version=input_version(request.inputs))
        )


async def test_토큰_회전은_충돌이나_보관을_만들지_않습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    first = await runs.get_or_create(job)
    changed = replace(
        job,
        request=replace(job.request, callback=replace(job.request.callback, token=str(new_tsid()))),
    )
    assert await runs.get_or_create(changed) == first and b"private-token" not in first.snapshot


async def test_종결_재전달은_바이트와_결과_버전을_유지합니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    saved = await runs.update_result(job.run_id, OWNER, success())
    assert await ProjectAnalysisRunDao(database).find_by_id(job.run_id) == saved
    assert await runs.find_by_request_id(job.request.request_id) == saved
    assert await runs.update_result(job.run_id, OWNER, success()) == saved
    with pytest.raises(ProjectRunConflictError):
        await runs.update_result(job.run_id, OWNER, ProjectFailureDto("LATE", "늦은 실패"))


async def test_끊긴_실행은_한_번_접수로_돌리고_두_번째는_중단으로_닫습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, -1))
    restarted = await runs.try_update(job.run_id, reclaim_expired)
    assert restarted is not None and (restarted.status, restarted.restarted) == (
        ProjectRunStatus.ACCEPTED,
        True,
    )
    assert await runs.get_or_create(job) == restarted
    await runs.update(job.run_id, claim(new_tsid(), -1))
    terminal = await runs.try_update(job.run_id, reclaim_expired)
    assert terminal is not None and terminal.status is ProjectRunStatus.TERMINAL
    assert await runs.get_or_create(job) == terminal
    with pytest.raises(ProjectRunConflictError):
        await runs.update(job.run_id, claim(new_tsid(), LEASE))


async def test_담당이_남은_실행은_넘겨받지_않고_종료로_끊긴_실행은_접수로_되돌립니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    assert await runs.try_update(job.run_id, reclaim_expired) is None

    released = await runs.update(job.run_id, unclaim(OWNER))

    assert (released.status, released.claimed_by, released.restarted) == (
        ProjectRunStatus.ACCEPTED,
        None,
        False,
    )
    assert await runs.find_by_id(job.run_id) == released


async def test_보관_오류는_성공이나_종결로_바뀌지_않습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    started = await runs.update(job.run_id, claim(OWNER, LEASE))
    engine = database.engine

    def fail(*args: Any) -> None:
        if args[2].startswith("UPDATE project_analysis_runs"):
            raise OSError("보관 실패")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError):
            await runs.update_result(job.run_id, OWNER, success())
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert await runs.find_by_id(job.run_id) == started


async def test_과거_결과의_열린_어휘는_현재_enum으로_재검증하지_않습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    await runs.update_result(job.run_id, OWNER, success())
    body = json.dumps(
        {"format_version": 1, "kind": "FUTURE_KIND", "label": "외부 관계", "definition_version": 8}
    )
    with factory() as session, session.begin():
        session.execute(
            update(ProjectRunRecord)
            .where(ProjectRunRecord.run_id == str(job.run_id))
            .values(
                result={
                    "version": str(Tsid(902)),
                    "body": body,
                    "digest": sha256(body.encode()).hexdigest(),
                    "failure": None,
                }
            )
        )
    restored = await runs.find_by_id(job.run_id)
    assert restored is not None and restored.result is not None
    assert restored.result.body == body.encode()


async def test_소유자의_갱신은_담당_기한을_늘리고_넘겨받힌_뒤의_갱신은_충돌입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    claimed = await runs.update(job.run_id, claim(OWNER, 1.0))
    await runs.renew_claim(job.run_id, OWNER, LEASE)
    renewed = await runs.find_by_id(job.run_id)
    with pytest.raises(ProjectRunConflictError):
        await runs.renew_claim(job.run_id, Tsid(999), LEASE)
    assert renewed is not None and renewed.claimed_until is not None
    assert claimed.claimed_until is not None and renewed.claimed_until > claimed.claimed_until
