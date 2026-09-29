import asyncio
import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import replace

import anyio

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
from heymoa.application.services.failure_sites import failure_where

__all__ = ["ProjectExecution"]

logger = logging.getLogger(__name__)

_LET_GO_SECONDS = 3.0
"""임대를 놓는 쓰기 하나의 상한입니다. 종료 중이면 ECS stopTimeout 안에서 다른 정리를 밀지 않습니다."""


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
        lease_seconds: float,
        report_stage: Callable[[ProjectStageReport], None] | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._runs = runs
        self._running = running
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory
        self._lease_seconds = lease_seconds
        self._report_stage = report_stage
        self._monotonic = monotonic

    async def accept(self, request: ProjectAnalysisRequest) -> ProjectRun:
        """임대가 지난 미완료 실행만 중단으로 종결합니다. 도는 실행은 그대로 돌려줍니다."""
        run = await self._accept(self._job(request))
        taken = await self._take_over(run)
        return taken if taken is not None else run

    async def execute(self, request: ProjectAnalysisRequest) -> ProjectRun:
        """자리가 없거나 다른 태스크가 도는 실행이면 건드리지 않고 지금 상태를 돌려줍니다.

        그때는 callback 이 없습니다. 계약상 콜백 대기 만료는 server 의 재요청 정책이 같은 POST 로 다시
        보냅니다(`openapi3-ai.yml` `createProjectAnalysis`). 자리를 기다리지 않는 것은 의도입니다.
        """
        job = self._job(request)
        run = await self._accept(job)
        async with self._running.claim(_seat_key(run.run_id)) as seated:
            if not seated:
                return run
            taken = await self._take_over(run)
            if taken is None:
                return run
            run = taken
            if run.status is ProjectRunStatus.ACCEPTED:
                run = await self._generate(
                    replace(job, run_id=run.run_id, input_version=run.input_version)
                )
                if run.status is not ProjectRunStatus.TERMINAL:
                    return run
            with self._measure("callback", run.purpose, run.run_id):
                await self._notifier.notify(run, request.callback)
            return run

    async def _generate(self, job: ProjectAnalysisJob) -> ProjectRun:
        """소유자를 세우고 임대를 쥔 채 생성합니다. 다른 태스크가 먼저 시작했으면 그 실행을 돌려줍니다."""
        owner = self._identifier()
        try:
            with self._measure("start", job.request.purpose, job.run_id):
                run = await self._runs.start(job.run_id, owner, self._lease_seconds)
        except ProjectRunConflictError:
            logger.info("다른 태스크가 먼저 시작한 프로젝트 분석입니다: run_id=%s", job.run_id)
            return await self._load(job.run_id, job.request.purpose)
        try:
            return await self._generate_owned(job, run, owner)
        except ProjectRunConflictError:
            logger.info(
                "다른 태스크가 넘겨받아 이 프로젝트 분석을 멈췄습니다: run_id=%s owner=%s",
                run.run_id,
                owner,
            )
            return await self._load(run.run_id, run.purpose)
        except BaseException:
            # 놓지 않으면 같은 POST 의 재요청이 임대 만료까지 도는 실행으로 봅니다.
            with anyio.CancelScope(shield=True), anyio.move_on_after(_LET_GO_SECONDS):
                await self._runs.drop_lease(run.run_id, owner)
            raise

    async def _generate_owned(
        self, job: ProjectAnalysisJob, run: ProjectRun, owner: Tsid
    ) -> ProjectRun:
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

    async def _take_over(self, run: ProjectRun) -> ProjectRun | None:
        """임대가 지난 실행을 중단으로 닫습니다. 임대가 남았으면 None 입니다(못 잡음).

        만료 판정과 종결은 보관소가 행을 잠근 한 트랜잭션에서 DB 시계로 합니다.
        """
        if run.status is not ProjectRunStatus.RUNNING:
            return run
        with self._measure("interrupt", run.purpose, run.run_id):
            taken = await self._runs.interrupt_stale(run.run_id)
        if taken is None:
            logger.info(
                "다른 태스크가 도는 프로젝트 분석이라 건드리지 않습니다: run_id=%s owner=%s",
                run.run_id,
                run.owner,
            )
        else:
            logger.warning("끊긴 프로젝트 분석을 중단으로 종결했습니다: run_id=%s", run.run_id)
        return taken

    async def _accept(self, job: ProjectAnalysisJob) -> ProjectRun:
        with self._measure("accept", job.request.purpose) as report:
            run = await self._runs.accept(job)
            report.run_id = run.run_id
            return run

    async def _load(self, run_id: Tsid, purpose: ProjectPurpose) -> ProjectRun:
        with self._measure("load", purpose, run_id):
            run = await self._runs.load(run_id)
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
                    logger.debug(
                        "프로젝트 분석 관측 실패: error_type=%s %s",
                        type(error).__name__,
                        failure_where(error),
                    )

    def _job(self, request: ProjectAnalysisRequest) -> ProjectAnalysisJob:
        return ProjectAnalysisJob(request, self._identifier(), self._input_version(request.inputs))


def _seat_key(run_id: Tsid) -> str:
    return f"project-analysis:{run_id}"
