import logging
from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectSuccess,
)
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
    ) -> None:
        self._runs = runs
        self._running = running
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory

    async def accept(self, request: ProjectAnalysisRequest) -> ProjectRun:
        run = await self._runs.accept(self._job(request))
        if run.status is not ProjectRunStatus.RUNNING:
            return run
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run.run_id)
            return await self._recover(run) if acquired else run

    async def execute(self, request: ProjectAnalysisRequest) -> ProjectRun:
        job = self._job(request)
        run = await self._runs.accept(job)
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run.run_id)
            if not acquired:
                return run
            run = await self._recover(run)
            if run.status is ProjectRunStatus.ACCEPTED:
                run = await self._generate(
                    replace(job, run_id=run.run_id, input_version=run.input_version)
                )
            await self._notifier.notify(run, request.callback)
            logger.info("프로젝트 분석 결과 전달 완료: run_id=%s", run.run_id)
            return run

    async def _generate(self, job: ProjectAnalysisJob) -> ProjectRun:
        owner = self._identifier()
        run = await self._runs.start(job.run_id, owner)
        logger.info("프로젝트 분석 실행 시작: run_id=%s purpose=%s", run.run_id, run.purpose.value)
        result = await self._generation.generate(job)
        outcome = (
            result
            if isinstance(result, ProjectFailure)
            else ProjectSuccess(self._identifier(), result)
        )
        return await self._runs.save_result(run.run_id, owner, outcome)

    async def _recover(self, run: ProjectRun) -> ProjectRun:
        if run.status is ProjectRunStatus.RUNNING:
            if run.owner is None:
                raise ValueError("실행 중 기록에 소유자가 없습니다")
            run = await self._runs.interrupt(run.run_id, run.owner)
            logger.info("프로젝트 분석 중단 종결: run_id=%s", run.run_id)
        return run

    async def _load(self, run_id: Tsid) -> ProjectRun:
        run = await self._runs.load(run_id)
        if run is None:
            raise ProjectRunConflictError("보관된 프로젝트 실행이 없습니다")
        return run

    def _job(self, request: ProjectAnalysisRequest) -> ProjectAnalysisJob:
        return ProjectAnalysisJob(request, self._identifier(), self._input_version(request.inputs))


def _lock_key(run_id: Tsid) -> str:
    return f"project-analysis:{run_id}"
