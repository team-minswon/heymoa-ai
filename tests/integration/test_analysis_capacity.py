from dataclasses import replace

import anyio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingRunStatus
from heymoa.application.dto.project_analysis.job import ProjectAnalysisJob
from heymoa.application.dto.project_analysis.run import ProjectRunStatus
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.infrastructure.container.lanes import build_analysis_running
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version as meeting_input_version
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns
from heymoa.infrastructure.persistence.project_archive import input_version
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import idle_indexing
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_execution as meeting_execution
from tests.integration import test_project_execution as execution

job = execution.job
inputs = execution.inputs
snapshot = execution.snapshot
meeting = meeting_execution.meeting
ONE_ANALYSIS = load_policies().database.model_copy(update={"analysis_share": 2})
"""분석 하나만 도는 몫입니다. 둘째 분석이 자리 없이 재접수를 기다리는지 봅니다."""


async def test_포화된_분석은_연결을_점유하지_않고_같은_접수로_재개합니다(
    schema: str, job: ProjectAnalysisJob
) -> None:
    engine = create_async_engine(schema, pool_size=2, max_overflow=0, pool_timeout=0.2)
    running = build_analysis_running(ONE_ANALYSIS)
    generation, notifier = execution.Generation(), execution.Notifier()
    generation.release = anyio.Event()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    service = ProjectExecution(
        PgProjectRuns(sessions),
        running,
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        lease_seconds=RUN_LEASE,
    )
    request = replace(job.request, request_id=new_tsid())
    try:
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(service.execute, job.request)
                await generation.entered.wait()
                try:
                    waiting = await service.execute(request)
                    first = await service.accept(job.request)
                    assert (waiting.status, first.status, generation.calls) == (
                        ProjectRunStatus.ACCEPTED,
                        ProjectRunStatus.RUNNING,
                        1,
                    )
                finally:
                    generation.release.set()
            completed = await service.execute(request)
            repeated = await service.execute(request)
        assert (completed.status, completed == repeated, generation.calls, len(notifier.runs)) == (
            ProjectRunStatus.TERMINAL,
            True,
            2,
            3,
        )
    finally:
        await engine.dispose()


async def test_프로젝트가_실행_중이면_회의도_같은_예산으로_재접수를_기다립니다(
    schema: str, job: ProjectAnalysisJob, meeting: MeetingInput
) -> None:
    engine = create_async_engine(schema, pool_size=2, max_overflow=0, pool_timeout=0.2)
    running = build_analysis_running(ONE_ANALYSIS)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    project_generation = execution.Generation()
    project_generation.release = anyio.Event()
    project = ProjectExecution(
        PgProjectRuns(sessions),
        running,
        project_generation,
        execution.Notifier(),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        lease_seconds=RUN_LEASE,
    )
    meeting_runs = PgMeetingRuns(sessions)
    meeting_generation = meeting_execution.Generation()
    notifier = meeting_execution.Notifier(meeting_runs)
    service = MeetingExecution(
        meeting_runs,
        running,
        meeting_generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=meeting_input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )
    request = MeetingAnalysisRequest(
        new_tsid(),
        meeting,
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        job.request.callback,
        KnowledgeReader(new_tsid(), new_tsid()),
    )
    try:
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(project.execute, job.request)
                await project_generation.entered.wait()
                try:
                    pending = await service.execute(request)
                    assert (pending.status, meeting_generation.calls) == (
                        MeetingRunStatus.ACCEPTED,
                        [],
                    )
                finally:
                    project_generation.release.set()
            completed = await service.execute(request)
            repeated = await service.execute(request)
        assert (
            completed.status,
            repeated == completed,
            len(meeting_generation.calls),
            len(notifier.calls),
        ) == (
            MeetingRunStatus.TERMINAL,
            True,
            2,
            2,
        )
    finally:
        await engine.dispose()
