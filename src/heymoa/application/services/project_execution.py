import asyncio
import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial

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
from heymoa.application.policies.runtime import RunLeasePolicy
from heymoa.application.services.run_leases import holding_lease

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
        lease: RunLeasePolicy,
        report_stage: Callable[[ProjectStageReport], None] | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runs = runs
        self._running = running
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory
        self._lease = lease
        self._report_stage = report_stage
        self._monotonic = monotonic
        self._clock = clock

    async def accept(self, request: ProjectAnalysisRequest) -> ProjectRun:
        """임대가 지난 미완료 실행만 중단으로 종결합니다. 도는 실행은 그대로 돌려줍니다."""
        run = await self._accept(self._job(request))
        if run.status is not ProjectRunStatus.RUNNING or run.is_leased(self._clock()):
            return run
        return await self._take_over(run)

    async def execute(self, request: ProjectAnalysisRequest) -> ProjectRun:
        """자리가 없거나 다른 태스크가 도는 실행이면 건드리지 않고 지금 상태를 돌려줍니다.

        그때는 callback 이 없습니다. 계약상 콜백 대기 만료는 server 의 재요청 정책이 같은 POST 로 다시
        보냅니다(`openapi3-ai.yml` `createProjectAnalysis`). 자리를 기다리지 않는 것은 의도입니다.
        """
        job = self._job(request)
        run = await self._accept(job)
        async with self._running.claim(_seat_key(run.run_id)) as seated:
            if not seated or run.is_leased(self._clock()):
                return run
            run = await self._take_over(run)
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
                run = await self._runs.start(job.run_id, owner, self._lease_expiry())
        except ProjectRunConflictError:
            logger.info("다른 태스크가 먼저 시작한 프로젝트 분석입니다: run_id=%s", job.run_id)
            return await self._load(job.run_id, job.request.purpose)
        async with holding_lease(
            partial(self._runs.renew_lease, run.run_id, owner),
            self._lease,
            self._clock,
            ProjectRunConflictError,
        ):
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

    async def _take_over(self, run: ProjectRun) -> ProjectRun:
        """임대가 지난 실행을 중단으로 닫습니다. 다른 태스크가 먼저 닫았으면 그 결과를 돌려줍니다."""
        try:
            return await self._recover(run)
        except ProjectRunConflictError:
            logger.info("다른 태스크가 먼저 넘겨받은 프로젝트 분석입니다: run_id=%s", run.run_id)
            return await self._load(run.run_id, run.purpose)

    def _lease_expiry(self) -> datetime:
        return self._clock() + timedelta(seconds=self._lease.seconds)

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
                    logger.debug("프로젝트 분석 관측 실패: error_type=%s", type(error).__name__)

    def _job(self, request: ProjectAnalysisRequest) -> ProjectAnalysisJob:
        return ProjectAnalysisJob(request, self._identifier(), self._input_version(request.inputs))


def _seat_key(run_id: Tsid) -> str:
    return f"project-analysis:{run_id}"
