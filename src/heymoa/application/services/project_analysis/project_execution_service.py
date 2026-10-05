import asyncio
import logging
import time
from collections.abc import Callable, Generator
from contextlib import AbstractAsyncContextManager, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial

import anyio

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectAnalysisRequestDto,
    ProjectFailureDto,
    ProjectPurpose,
    ProjectSuccessDto,
)
from heymoa.application.dto.project_analysis.report import ProjectStage, ProjectStageReportDto
from heymoa.application.dto.project_analysis.run import (
    ProjectAnalysisRunDto,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_analysis import (
    ProjectAnalysisRunRepository,
    ProjectResultGeneration,
    ProjectResultNotifier,
)
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.run_claims import (
    LeaseUnconfirmedError,
    ReportRenewal,
    RunEvent,
    let_go,
    renewing_lease,
)

__all__ = ["ProjectExecutionService"]

logger = logging.getLogger(__name__)

SHUTDOWN_CLEANUP_SECONDS = 3.0
"""종료 중 정리에 쓰는 시간 상한입니다. ECS stopTimeout(120초) 안에서 다른 종료 작업을 밀지 않습니다."""


class ProjectExecutionService:
    def __init__(
        self,
        runs: ProjectAnalysisRunRepository,
        generation: ProjectResultGeneration,
        notifier: ProjectResultNotifier,
        *,
        identifier_factory: Callable[[], Tsid],
        input_version_factory: Callable[[ProjectInputDto], str],
        lease_seconds: float,
        lease_renewal: LeaseRenewalPolicy | None = None,
        report_stage: Callable[[ProjectStageReportDto], None] | None = None,
        report_event: Callable[[RunEvent], None] | None = None,
        report_renewal: ReportRenewal | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._runs = runs
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory
        self._lease_seconds = lease_seconds
        self._lease_renewal = lease_renewal
        self._report_renewal = report_renewal
        self._report_stage = report_stage
        self._report_event = report_event
        self._monotonic = monotonic

    async def execute_queued(
        self, request: ProjectAnalysisRequestDto, requested_at: datetime
    ) -> bool:
        """큐에서 꺼낸 요청입니다. 결과를 보냈을 때만 참이고, 그때만 메시지를 지웁니다.

        자리는 소비자가 받기 전에 잡아 두었고 겹침은 실행 담당이 막습니다. 담당 기한이 지난 실행은 소유자가
        죽고 메시지가 다시 나타난 것이라 한 번 처음부터 다시 돌립니다. 우리 종료로 취소되면 그 한 번을
        쓰지 않도록 새 접수로 되돌립니다 — 배포가 연달아 와도 실패로 굳지 않습니다.
        """
        job = self._job(request)
        run = await self._accept(job)
        taken, transitioned = await self._take_over(run)
        if taken is None:
            return False
        if taken.status is not ProjectRunStatus.ACCEPTED:
            if not transitioned:
                # 이미 종결돼 있던 결과의 재배달입니다. 중단으로 막 닫은 실행은 처음 보내는 것이라 세지 않습니다.
                self._report_run_event("callback_resent")
            await self._notify(taken, request.callback)
            return True
        return await self._run(
            replace(job, run_id=taken.run_id, input_version=taken.input_version),
            request,
            requested_at,
        )

    async def resend_archived(
        self, request_id: Tsid, target_for: Callable[[str], CallbackTarget | None]
    ) -> bool:
        """server 가 본문을 더 주지 않는 재배달입니다. 종결 결과가 보관돼 있으면 다시 보냅니다.

        callback 이 실패한 메시지가 server 의 요청 기한을 넘겨 다시 오면 본문 조회가 비는데, 그때
        메시지만 지우면 보관된 결과가 server 로 영영 가지 않습니다. server 는 같은 본문을 다시
        받아도 같은 답을 주므로 이미 받았던 결과를 또 보내도 됩니다. 전달 오류는 올려 메시지를
        남기고, 보낼 것이 없으면 참(지움)입니다.
        """
        run = await self._runs.find_by_request_id(request_id)
        if run is None or run.status is not ProjectRunStatus.TERMINAL:
            logger.info(
                "server 에 없거나 더 새 요청에 밀린 프로젝트 분석 요청이라 지웁니다: request_id=%s status=%s",
                request_id,
                "none" if run is None else run.status.value,
            )
            return True
        target = target_for(run.callback_url)
        if target is None:
            logger.error(
                "보관된 프로젝트 분석 결과의 callback 주소를 읽을 수 없어 지웁니다: request_id=%s",
                request_id,
            )
            return True
        logger.info(
            "server 에 없는 프로젝트 분석 요청의 보관 결과를 다시 보냅니다: run_id=%s", run.run_id
        )
        self._report_run_event("callback_resent")
        await self._notify(run, target)
        return True

    async def _run(
        self, job: ProjectAnalysisJobDto, request: ProjectAnalysisRequestDto, requested_at: datetime
    ) -> bool:
        """소유자를 세우고 담당을 쥔 채 생성하고 전달합니다. 다른 태스크가 먼저 시작했으면 거짓입니다.

        취소는 우리 종료라 끊긴 실행을 새 접수로 되돌립니다. 그 밖의 예외는 담당을 그 자리에서 놓아, 다음
        수신이 담당 기한 만료를 기다리지 않고 끊긴 실행으로 넘겨받습니다.
        """
        owner = self._identifier()
        purpose = job.request.purpose
        claimed_at = time.monotonic()
        try:
            with self._measure("start", purpose, job.run_id):
                run = await self._runs.update(job.run_id, self._claim(owner))
        except ProjectRunConflictError:
            logger.info("다른 태스크가 먼저 시작한 프로젝트 분석입니다: run_id=%s", job.run_id)
            return False
        logger.info(
            "프로젝트 분석 실행 시작: run_id=%s request_id=%s owner=%s queued_ms=%d",
            run.run_id,
            run.request_id,
            owner,
            _elapsed_ms(requested_at, datetime.now(UTC)),
        )
        try:
            async with self._lease_renewed(job.run_id, owner, claimed_at):
                run = await self._generate(job, run, owner)
                await self._notify(run, request.callback)
        except asyncio.CancelledError:
            await self._release_after_shutdown(job.run_id, owner, purpose)
            raise
        except (ProjectRunConflictError, LeaseUnconfirmedError):
            logger.info(
                "다른 태스크가 넘겨받아 이 프로젝트 분석을 멈췄습니다: run_id=%s owner=%s",
                job.run_id,
                owner,
            )
            return False
        except Exception:
            await let_go(partial(self._runs.update, job.run_id, _drop(owner)), job.run_id)
            raise
        return True

    async def _generate(
        self, job: ProjectAnalysisJobDto, run: ProjectAnalysisRunDto, owner: Tsid
    ) -> ProjectAnalysisRunDto:
        with self._measure("generation", run.purpose, run.run_id) as report:
            result = await self._generation.generate(job)
            if isinstance(result, ProjectFailureDto):
                report.outcome = "failure"
                report.error_type = result.code
        outcome = (
            result
            if isinstance(result, ProjectFailureDto)
            else ProjectSuccessDto(self._identifier(), result)
        )
        with self._measure("save_result", run.purpose, run.run_id):
            run = await self._runs.update_result(run.run_id, owner, outcome)
        logger.info(
            "프로젝트 분석 종결: run_id=%s request_id=%s outcome=%s",
            run.run_id,
            run.request_id,
            "failure" if isinstance(result, ProjectFailureDto) else "success",
        )
        return run

    def _claim(
        self, worker: Tsid
    ) -> Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto]:
        """보관소 시계의 지금부터 담당 기한만큼 이 작업자가 맡습니다. 갱신이 켜지면 그 TTL, 아니면 `lease_seconds`."""
        seconds = self._lease_ttl()
        return lambda run, now: run.claim(worker, now + timedelta(seconds=seconds))

    def _lease_ttl(self) -> float:
        return (
            self._lease_seconds if self._lease_renewal is None else self._lease_renewal.ttl_seconds
        )

    def _lease_renewed(
        self, run_id: Tsid, owner: Tsid, claimed_at: float
    ) -> AbstractAsyncContextManager[None]:
        """생성·전달이 도는 동안 담당 기한을 주기마다 보관소 시계로 늘립니다. 소유권을 잃으면 블록을 취소합니다.

        `claimed_at` 은 claim 쓰기를 시작한 `time.monotonic()` 입니다. 첫 확인 예산이 거기서 시작합니다.
        """
        seconds = self._lease_ttl()
        return renewing_lease(
            partial(
                self._runs.update,
                run_id,
                lambda run, now: run.renew_claim(owner, now + timedelta(seconds=seconds)),
            ),
            self._lease_renewal,
            run_id,
            conflict=ProjectRunConflictError,
            claimed_at=claimed_at,
            report=self._report_renewal,
        )

    async def _notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
        with self._measure("callback", run.purpose, run.run_id):
            await self._notifier.notify(run, target)

    async def _take_over(
        self, run: ProjectAnalysisRunDto
    ) -> tuple[ProjectAnalysisRunDto | None, bool]:
        """담당 기한이 지난 실행을 넘겨받습니다. 담당 기한이 남았으면 None 입니다(못 잡음).

        둘째 값은 이 호출이 실제로 넘겨받았는지입니다. 잠그기 전에 다른 태스크가 종결했으면 규칙이
        행을 그대로 돌려주고, 그것은 인수가 아니라 종결 결과의 재배달입니다.

        만료 판정과 넘겨받기는 보관소가 행을 잠근 한 트랜잭션에서 DB 시계로 합니다.
        """
        if run.status is not ProjectRunStatus.RUNNING:
            return run, False
        locked_running = False

        def change(locked: ProjectAnalysisRunDto, now: datetime) -> ProjectAnalysisRunDto | None:
            nonlocal locked_running
            locked_running = locked.status is ProjectRunStatus.RUNNING
            return locked.reclaim_expired(now)

        with self._measure("interrupt", run.purpose, run.run_id):
            taken = await self._runs.try_update(run.run_id, change)
        if taken is None:
            logger.info(
                "다른 태스크가 도는 프로젝트 분석이라 건드리지 않습니다: run_id=%s owner=%s",
                run.run_id,
                run.claimed_by,
            )
            self._report_run_event("busy")
            return None, False
        if not locked_running:
            logger.info(
                "잠그기 전에 다른 태스크가 종결한 프로젝트 분석입니다: run_id=%s", run.run_id
            )
            return taken, False
        if taken.status is ProjectRunStatus.ACCEPTED:
            logger.warning("끊긴 프로젝트 분석을 처음부터 다시 돌립니다: run_id=%s", run.run_id)
            self._report_run_event("takeover_restart")
        else:
            # 정상 종료가 아닙니다 — 결과가 `EXECUTION_INTERRUPTED` 로 굳고 사용자가 새 요청을 넣어야 풀립니다.
            logger.warning("끊긴 프로젝트 분석을 중단으로 종결했습니다: run_id=%s", run.run_id)
            self._report_run_event("takeover_interrupt")
        return taken, True

    async def _release_after_shutdown(
        self, run_id: Tsid, owner: Tsid, purpose: ProjectPurpose
    ) -> None:
        """자기 owner 로만 되돌립니다. 임대를 넘긴 뒤라면 현재 소유자의 실행을 건드리지 않습니다.

        소유자 비교는 보관소가 행을 잠근 트랜잭션에서 합니다. 먼저 읽고 따로 쓰면 그 사이에 인수됩니다.
        못 되돌리면 다음 수신이 끊긴 실행으로 보고 한 번 다시 돌립니다. 종료를 오래 붙잡지 않습니다.
        """
        with anyio.CancelScope(shield=True), anyio.move_on_after(SHUTDOWN_CLEANUP_SECONDS):
            try:
                with self._measure("release", purpose, run_id):
                    await self._runs.update(run_id, _unclaim(owner))
                logger.info("종료로 끊긴 프로젝트 분석을 접수로 되돌렸습니다: run_id=%s", run_id)
                return
            except ProjectRunConflictError as error:
                logger.info(
                    "종료로 끊긴 프로젝트 분석은 이미 다른 소유자의 것이라 두었습니다: run_id=%s owner=%s reason=%s",
                    run_id,
                    owner,
                    error,
                )
                return
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "종료로 끊긴 프로젝트 분석을 접수로 못 되돌렸습니다: run_id=%s error_type=%s %s",
                    run_id,
                    type(error).__name__,
                    failure_where(error),
                )
                return
        logger.warning("종료로 끊긴 프로젝트 분석을 되돌리다 시간을 넘겼습니다: run_id=%s", run_id)

    def _report_run_event(self, event: RunEvent) -> None:
        """관측 실패가 실행을 깨지 않게 합니다."""
        if self._report_event is None:
            return
        try:
            self._report_event(event)
        except Exception as error:
            logger.debug(
                "프로젝트 분석 관측 실패: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )

    async def _accept(self, job: ProjectAnalysisJobDto) -> ProjectAnalysisRunDto:
        with self._measure("accept", job.request.purpose) as report:
            run = await self._runs.get_or_create(job)
            report.run_id = run.run_id
            return run

    @contextmanager
    def _measure(
        self, stage: ProjectStage, purpose: ProjectPurpose, run_id: Tsid | None = None
    ) -> Generator[ProjectStageReportDto]:
        report = ProjectStageReportDto(purpose, stage, run_id)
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

    def _job(self, request: ProjectAnalysisRequestDto) -> ProjectAnalysisJobDto:
        return ProjectAnalysisJobDto(
            request, self._identifier(), self._input_version(request.inputs)
        )


def _elapsed_ms(since: datetime, now: datetime) -> int:
    return int((now - since).total_seconds() * 1000)


def _drop(worker: Tsid) -> Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto]:
    """담당 기한을 지금으로 당겨, 다음 수신이 기다리지 않고 이어받게 합니다."""
    return lambda run, now: run.drop_claim(worker, now)


def _unclaim(worker: Tsid) -> Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto]:
    """우리 종료로 끊긴 실행을 새 접수로 되돌립니다."""
    return lambda run, _: run.unclaim(worker)
