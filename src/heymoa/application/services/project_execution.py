import asyncio
import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import replace

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectPurpose,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.report import ProjectStage, ProjectStageReport
from heymoa.application.dto.project_analysis.run import (
    ProjectRun,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.project_analysis import (
    ProjectResultGeneration,
    ProjectResultNotifier,
    ProjectRuns,
)

__all__ = ["ProjectExecution"]

logger = logging.getLogger(__name__)


class ProjectExecution:
    def __init__(
        self,
        runs: ProjectRuns,
        running: SingleFlight,
        generation: ProjectResultGeneration,
        notifier: ProjectResultNotifier,
        *,
        identifier_factory: Callable[[], Tsid],
        input_version_factory: Callable[[ProjectInput], str],
        report_stage: Callable[[ProjectStageReport], None] | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._runs = runs
        self._running = running
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory
        self._report_stage = report_stage
        self._monotonic = monotonic

    async def accept(self, request: ProjectAnalysisRequest) -> ProjectRun:
        run = await self._accept(self._job(request))
        if run.status is not ProjectRunStatus.RUNNING:
            return run
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run)
            return await self._recover(run) if acquired else run

    async def execute(self, request: ProjectAnalysisRequest) -> ProjectRun:
        job = self._job(request)
        run = await self._accept(job)
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run)
            if not acquired:
                return run
            run = await self._recover(run)
            if run.status is ProjectRunStatus.ACCEPTED:
                run = await self._generate(
                    replace(job, run_id=run.run_id, input_version=run.input_version)
                )
            with self._measure("callback", run.purpose, run.run_id):
                await self._notifier.notify(run, request.callback)
            return run

    async def _generate(self, job: ProjectAnalysisJob) -> ProjectRun:
        owner = self._identifier()
        with self._measure("start", job.request.purpose, job.run_id):
            run = await self._runs.start(job.run_id, owner)
        with self._measure("generation", run.purpose, run.run_id) as report:
            result = await self._generation.generate(job)
            if isinstance(result, ProjectFailure):
                report.outcome = "failure"
                report.error_type = result.code
        outcome = (
            result
            if isinstance(result, ProjectFailure)
            else ProjectSuccess(self._identifier(), result)
        )
        with self._measure("save_result", run.purpose, run.run_id):
            return await self._runs.save_result(run.run_id, owner, outcome)

    async def _recover(self, run: ProjectRun) -> ProjectRun:
        if run.status is ProjectRunStatus.RUNNING:
            if run.owner is None:
                raise ValueError("실행 중 기록에 소유자가 없습니다")
            with self._measure("interrupt", run.purpose, run.run_id):
                run = await self._runs.interrupt(run.run_id, run.owner)
        return run

    async def _accept(self, job: ProjectAnalysisJob) -> ProjectRun:
        with self._measure("accept", job.request.purpose) as report:
            run = await self._runs.accept(job)
            report.run_id = run.run_id
            return run

    async def _load(self, previous: ProjectRun) -> ProjectRun:
        with self._measure("load", previous.purpose, previous.run_id):
            run = await self._runs.load(previous.run_id)
            if run is None:
                raise ProjectRunConflictError("보관된 프로젝트 실행이 없습니다")
            return run

    @contextmanager
    def _measure(
        self, stage: ProjectStage, purpose: ProjectPurpose, run_id: Tsid | None = None
    ) -> Generator[ProjectStageReport]:
        report = ProjectStageReport(purpose, stage, run_id)
        started = self._monotonic()
        try:
            yield report
        except asyncio.CancelledError:
            report.outcome = "cancelled"
            report.error_type = "CancelledError"
            raise
        except Exception as error:
            report.outcome = "failure"
            report.error_type = type(error).__name__
            raise
        finally:
            report.elapsed_ms = max(0, (self._monotonic() - started) * 1000)
            if self._report_stage is not None:
                try:
                    self._report_stage(report)
                except Exception as error:
                    logger.debug("프로젝트 분석 관측 실패: error_type=%s", type(error).__name__)

    def _job(self, request: ProjectAnalysisRequest) -> ProjectAnalysisJob:
        return ProjectAnalysisJob(request, self._identifier(), self._input_version(request.inputs))


def _lock_key(run_id: Tsid) -> str:
    return f"project-analysis:{run_id}"
