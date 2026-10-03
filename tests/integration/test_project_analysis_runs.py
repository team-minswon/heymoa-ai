import json
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from hashlib import sha256
from typing import Any

import anyio
import pytest
from sqlalchemy import delete, event, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectPurpose,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.run import ProjectRunConflictError, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.runs.project import PgProjectRuns
from heymoa.infrastructure.persistence.runs.project_archive import input_version
from heymoa.infrastructure.persistence.runs.rows import ProjectRunRecord
from tests.doubles.database import database_for
from tests.factories.policies import BUDGET, POOL
from tests.unit.application.project_analysis import test_references as references

snapshot = references.snapshot
inputs = references.inputs
OWNER = Tsid(901)
LEASE = 60.0


@pytest.fixture
def database(schema: str) -> Iterator[Database]:
    made = database_for(schema)
    yield made
    made.engine.dispose()


@pytest.fixture
async def factory(schema: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(schema, POOL, BUDGET)
    sessions = create_session_factory(engine)
    try:
        yield sessions
    finally:
        async with sessions() as session, session.begin():
            await session.execute(delete(ProjectRunRecord))
        await engine.dispose()


@pytest.fixture
def job(inputs: ProjectInput) -> ProjectAnalysisJob:
    return ProjectAnalysisJob(
        ProjectAnalysisRequest(
            new_tsid(),
            ProjectPurpose.CONCEPT_SUMMARY,
            inputs,
            CallbackTarget("https://server.test/callback", "private-token"),
        ),
        new_tsid(),
        input_version(inputs),
    )


def success() -> ProjectSuccess:
    return ProjectSuccess(Tsid(902), ProjectSummary((), "원본 기준", "근거 부족"))


async def test_동시_접수는_첫_실행으로_수렴합니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    results = []

    async def accept(value: ProjectAnalysisJob) -> None:
        results.append(await runs.accept(value))

    async with anyio.create_task_group() as group:
        group.start_soon(accept, job)
        group.start_soon(accept, replace(job, run_id=new_tsid()))
    assert results[0] == results[1]


@pytest.mark.parametrize("change", ["input", "callback"])
async def test_동일_요청의_다른_내용은_충돌입니다(
    database: Database, factory: Any, job: ProjectAnalysisJob, change: str
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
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
        await runs.accept(
            replace(job, request=request, input_version=input_version(request.inputs))
        )


async def test_토큰_회전은_충돌이나_보관을_만들지_않습니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    first = await runs.accept(job)
    changed = replace(
        job,
        request=replace(job.request, callback=replace(job.request.callback, token=str(new_tsid()))),
    )
    assert await runs.accept(changed) == first and b"private-token" not in first.snapshot


async def test_종결_재전달은_바이트와_결과_버전을_유지합니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER, LEASE)
    saved = await runs.save_result(job.run_id, OWNER, success())
    assert await PgProjectRuns(database).load(job.run_id) == saved
    assert await runs.save_result(job.run_id, OWNER, success()) == saved
    with pytest.raises(ProjectRunConflictError):
        await runs.save_result(job.run_id, OWNER, ProjectFailure("LATE", "늦은 실패"))


async def test_끊긴_실행은_한_번_접수로_돌리고_두_번째는_중단으로_닫습니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER, -1)
    restarted = await runs.restart_stale(job.run_id)
    assert restarted is not None and (restarted.status, restarted.restarted) == (
        ProjectRunStatus.ACCEPTED,
        True,
    )
    assert await runs.accept(job) == restarted
    await runs.start(job.run_id, new_tsid(), -1)
    terminal = await runs.restart_stale(job.run_id)
    assert terminal is not None and terminal.status is ProjectRunStatus.TERMINAL
    assert await runs.accept(job) == terminal
    with pytest.raises(ProjectRunConflictError):
        await runs.start(job.run_id, new_tsid(), LEASE)


async def test_임대가_남은_실행은_넘겨받지_않고_종료로_끊긴_실행은_접수로_되돌립니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER, LEASE)
    assert await runs.restart_stale(job.run_id) is None

    released = await runs.release(job.run_id, OWNER)

    assert (released.status, released.owner, released.restarted) == (
        ProjectRunStatus.ACCEPTED,
        None,
        False,
    )
    assert await runs.load(job.run_id) == released


async def test_보관_오류는_성공이나_종결로_바뀌지_않습니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
    started = await runs.start(job.run_id, OWNER, LEASE)
    engine = database.engine

    def fail(*args: Any) -> None:
        if args[2].startswith("UPDATE project_analysis_runs"):
            raise OSError("보관 실패")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError):
            await runs.save_result(job.run_id, OWNER, success())
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert await runs.load(job.run_id) == started


async def test_과거_결과의_열린_어휘는_현재_enum으로_재검증하지_않습니다(
    database: Database, factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(database)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER, LEASE)
    await runs.save_result(job.run_id, OWNER, success())
    body = json.dumps(
        {"format_version": 1, "kind": "FUTURE_KIND", "label": "외부 관계", "definition_version": 8}
    )
    async with factory() as session, session.begin():
        await session.execute(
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
    restored = await runs.load(job.run_id)
    assert restored is not None and restored.result is not None
    assert restored.result.body == body.encode()
