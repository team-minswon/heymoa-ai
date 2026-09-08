import json
from collections.abc import AsyncIterator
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
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns, ProjectRunRecord
from heymoa.infrastructure.persistence.project_archive import input_version
from tests.factories.policies import POOL
from tests.unit.application.project_analysis import test_references as references

meeting = references.meeting
snapshot = references.snapshot
inputs = references.inputs
OWNER = Tsid(901)


@pytest.fixture
async def factory(schema: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(schema, POOL)
    sessions = create_session_factory(engine)
    try:
        yield sessions
    finally:
        async with sessions() as session, session.begin():
            await session.execute(delete(ProjectRunRecord))
        await engine.dispose()


@pytest.fixture
def job(inputs: ProjectInput) -> ProjectAnalysisJob:
    inputs = replace(inputs, meeting=None)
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


async def test_동시_접수는_첫_실행으로_수렴합니다(factory: Any, job: ProjectAnalysisJob) -> None:
    runs = PgProjectRuns(factory)
    results = []

    async def accept(value: ProjectAnalysisJob) -> None:
        results.append(await runs.accept(value))

    async with anyio.create_task_group() as group:
        group.start_soon(accept, job)
        group.start_soon(accept, replace(job, run_id=new_tsid()))
    assert results[0] == results[1]


@pytest.mark.parametrize("change", ["input", "purpose", "callback", "previous"])
async def test_동일_요청의_다른_내용은_충돌입니다(
    factory: Any, job: ProjectAnalysisJob, inputs: ProjectInput, change: str
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    request = job.request
    if change == "input":
        request = replace(
            request,
            inputs=replace(
                request.inputs, project=replace(request.inputs.project, description="변경")
            ),
        )
    elif change == "purpose":
        request = replace(request, purpose=ProjectPurpose.COMPARISON, inputs=inputs)
    elif change == "callback":
        request = replace(request, callback=CallbackTarget("https://server.test/other", None))
    else:
        request = replace(request, previous_run_id=new_tsid())
    with pytest.raises(ProjectRunConflictError):
        await runs.accept(
            replace(job, request=request, input_version=input_version(request.inputs))
        )


async def test_토큰_회전은_충돌이나_보관을_만들지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    first = await runs.accept(job)
    changed = replace(
        job,
        request=replace(
            job.request, callback=replace(job.request.callback, token=str(new_tsid()))
        ),
    )
    assert await runs.accept(changed) == first and b"private-token" not in first.snapshot


async def test_종결_재전달은_바이트와_결과_버전을_유지합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER)
    saved = await runs.save_result(job.run_id, OWNER, success())
    assert await PgProjectRuns(factory).load(job.run_id) == saved
    assert await runs.save_result(job.run_id, OWNER, success()) == saved
    with pytest.raises(ProjectRunConflictError):
        await runs.save_result(job.run_id, OWNER, ProjectFailure("LATE", "늦은 실패"))


async def test_중단_실행은_같은_요청으로_재생성하지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER)
    terminal = await runs.interrupt(job.run_id, OWNER)
    assert await runs.accept(job) == terminal
    with pytest.raises(ProjectRunConflictError):
        await runs.start(job.run_id, new_tsid())


@pytest.mark.parametrize("invalid", ["missing", "unfinished", "scope"])
async def test_잘못된_이전_실행은_접수_전체를_롤백합니다(
    factory: Any, job: ProjectAnalysisJob, invalid: str
) -> None:
    runs = PgProjectRuns(factory)
    previous = await runs.accept(job)
    if invalid == "scope":
        await runs.start(previous.run_id, OWNER)
        await runs.save_result(previous.run_id, OWNER, success())
    request = replace(
        job.request,
        request_id=new_tsid(),
        previous_run_id=new_tsid() if invalid == "missing" else previous.run_id,
    )
    if invalid == "scope":
        request = replace(
            request,
            inputs=replace(
                request.inputs, project=replace(request.inputs.project, project_id=new_tsid())
            ),
        )
    next_job = replace(
        job, request=request, run_id=new_tsid(), input_version=input_version(request.inputs)
    )
    with pytest.raises(ProjectRunConflictError):
        await runs.accept(next_job)
    assert await runs.load(next_job.run_id) is None


async def test_보관_오류는_성공이나_종결로_바뀌지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    started = await runs.start(job.run_id, OWNER)
    engine = factory.kw["bind"].sync_engine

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
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER)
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


async def test_다른_목적_결과는_보관하지_않습니다(
    factory: Any, job: ProjectAnalysisJob, inputs: ProjectInput
) -> None:
    request = replace(job.request, purpose=ProjectPurpose.COMPARISON, inputs=inputs)
    job = replace(job, request=request, input_version=input_version(inputs))
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, OWNER)
    with pytest.raises(ValueError):
        await runs.save_result(job.run_id, OWNER, success())
    restored = await runs.load(job.run_id)
    assert restored is not None and restored.status is ProjectRunStatus.RUNNING
