import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Literal

import anyio

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import (
    MeetingAnalysisJobDto,
    MeetingAnalysisRequestDto,
)
from heymoa.application.dto.meeting_analysis.result import EVALUATION_RETIRED, RegionFailureDto
from heymoa.application.dto.meeting_analysis.run import (
    MeetingAnalysisRunDto,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingRegionGeneration,
    MeetingResultNotifier,
)
from heymoa.application.interfaces.meeting_runs import MeetingAnalysisRunRepository
from heymoa.application.interfaces.search.transcript_search import TranscriptIndexer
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
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["MeetingExecutionService", "ReleaseOutcome"]

logger = logging.getLogger(__name__)

SHUTDOWN_CLEANUP_SECONDS = 3.0
"""종료 중 정리에 쓰는 시간 상한입니다. ECS stopTimeout(120초) 안에서 다른 종료 작업을 밀지 않습니다."""

type ReleaseOutcome = Literal["released", "conflict", "failed", "timeout"]
"""종료 정리가 어떻게 끝났는지입니다. `conflict` 는 임대를 넘긴 뒤라 현재 소유자의 실행을 둔 것입니다."""


class MeetingExecutionService:
    def __init__(
        self,
        runs: MeetingAnalysisRunRepository,
        generation: MeetingRegionGeneration,
        notifier: MeetingResultNotifier,
        *,
        identifier_factory: Callable[[], Tsid],
        input_version_factory: Callable[[MeetingInputDto], str],
        indexing: TranscriptIndexer,
        indexing_timeout_seconds: float,
        lease_seconds: float,
        lease_renewal: LeaseRenewalPolicy | None = None,
        report_regions: Callable[[MeetingAnalysisRunDto], None] | None = None,
        report_release: Callable[[ReleaseOutcome], None] | None = None,
        report_event: Callable[[RunEvent], None] | None = None,
        report_renewal: ReportRenewal | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runs = runs
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory
        self._indexing = indexing
        self._indexing_timeout = indexing_timeout_seconds
        self._lease_seconds = lease_seconds
        self._lease_renewal = lease_renewal
        self._report_renewal = report_renewal
        self._report_regions = report_regions
        self._report_release = report_release
        self._report_event = report_event
        self._clock = clock

    async def accept(self, request: MeetingAnalysisRequestDto) -> MeetingAnalysisRunDto:
        """생성 없이 접수 상태를 돌려주고, 담당 기한이 지난 미완료 실행만 종결합니다."""
        run = await self._runs.get_or_create(self._job(request))
        taken, _ = await self._take_over(run, MeetingAnalysisRunDto.interrupt_expired)
        return taken if taken is not None else run

    async def execute(self, request: MeetingAnalysisRequestDto) -> MeetingAnalysisRunDto:
        """요청 하나를 실행합니다. 같은 요청의 생성은 한 번만 시작하고 재전달은 보관한 결과를 씁니다."""
        job = self._job(request)
        run = await self._runs.get_or_create(job)
        run, _ = await self._execute(job, run, request, queued=False, requested_at=None)
        return run

    async def execute_queued(
        self, request: MeetingAnalysisRequestDto, requested_at: datetime
    ) -> bool:
        """큐에서 꺼낸 요청을 실행합니다.

        담당 기한이 지난 실행은 남은 영역만 한 번 다시 돌립니다. 우리 종료로 취소되면 새 접수로 되돌립니다.

        Returns:
            결과를 보냈으면 True 이고, 그때만 메시지를 지웁니다.
        """
        job = self._job(request)
        run = await self._runs.get_or_create(job)
        _, delivered = await self._execute(
            job, run, request, queued=True, requested_at=requested_at
        )
        return delivered

    async def resend_archived(
        self, request_id: Tsid, target_for: Callable[[str], CallbackTarget | None]
    ) -> bool:
        """server 가 본문을 더 주지 않는 재배달에서 보관된 종결 결과를 다시 보냅니다.

        Returns:
            보낼 것이 없으면 True(메시지 삭제)입니다. 전달 오류는 올려 메시지를 남깁니다.
        """
        run = await self._runs.find_by_request_id(request_id)
        if run is None or run.status is not MeetingRunStatus.TERMINAL:
            logger.info(
                "server 에 없는 회의 분석 요청이라 지웁니다: request_id=%s status=%s",
                request_id,
                "none" if run is None else run.status.value,
            )
            return True
        target = target_for(run.callback_url)
        if target is None:
            logger.error(
                "보관된 회의 분석 결과의 callback 주소를 읽을 수 없어 지웁니다: request_id=%s",
                request_id,
            )
            return True
        logger.info(
            "server 에 없는 회의 분석 요청의 보관 결과를 다시 보냅니다: run_id=%s", run.run_id
        )
        self._report_run_event("callback_resent")
        await self._notify_result(run, target)
        return True

    async def _execute(
        self,
        job: MeetingAnalysisJobDto,
        run: MeetingAnalysisRunDto,
        request: MeetingAnalysisRequestDto,
        *,
        queued: bool,
        requested_at: datetime | None,
    ) -> tuple[MeetingAnalysisRunDto, bool]:
        rule = (
            MeetingAnalysisRunDto.reclaim_expired
            if queued
            else MeetingAnalysisRunDto.interrupt_expired
        )
        taken, transitioned = await self._take_over(run, rule)
        if taken is None:
            return run, False
        if taken.status is not MeetingRunStatus.ACCEPTED:
            if not transitioned:
                self._report_run_event("callback_resent")
            await self._notify_result(taken, request.callback)
            return taken, True
        return await self._run(
            replace(job, run_id=taken.run_id), request, queued=queued, requested_at=requested_at
        )

    async def _run(
        self,
        job: MeetingAnalysisJobDto,
        request: MeetingAnalysisRequestDto,
        *,
        queued: bool,
        requested_at: datetime | None,
    ) -> tuple[MeetingAnalysisRunDto, bool]:
        """준비를 기다린 뒤 실행 소유자를 세우고 생성과 전달을 돌립니다.

        이어받은 실행은 아직 정해지지 않은 영역만 만듭니다. 큐 경로의 취소는 끊긴 실행을 새 접수로 되돌리고,
        그 밖의 예외·취소는 담당을 그 자리에서 놓습니다.
        """
        waiting = self._clock()
        failure = await self._generation.find_failure(job)
        owner = self._identifier()
        claimed_at = time.monotonic()
        try:
            run = await self._runs.update(job.run_id, self._claim(owner))
        except MeetingRunConflictError:
            logger.info("준비를 보는 사이 다른 태스크가 먼저 시작했습니다: run_id=%s", job.run_id)
            return await self._load(job.run_id), False
        started = self._clock()
        logger.info(
            "회의 분석 실행 시작: run_id=%s request_id=%s owner=%s queued_ms=%s ready_ms=%d",
            run.run_id,
            run.request_id,
            owner,
            _elapsed_ms(requested_at, started) if requested_at else "-",
            _elapsed_ms(waiting, started),
        )
        try:
            async with (
                self._indexing_alongside(request.inputs),
                self._lease_renewed(job.run_id, owner, claimed_at),
            ):
                pending = replace(job, requested=run.pending_regions)
                run = await self._generate(run, owner, pending, failure, request.callback)
                await self._notify_result(run, request.callback)
        except asyncio.CancelledError:
            if queued:
                await self._release_after_shutdown(job.run_id, owner)
            else:
                await let_go(partial(self._runs.update, job.run_id, _drop(owner)), job.run_id)
            raise
        except (MeetingRunConflictError, LeaseUnconfirmedError):
            logger.info(
                "다른 태스크가 넘겨받아 이 회의 분석을 멈췄습니다: run_id=%s owner=%s",
                job.run_id,
                owner,
            )
            return await self._load(job.run_id), False
        except Exception:
            await let_go(partial(self._runs.update, job.run_id, _drop(owner)), job.run_id)
            raise
        return run, True

    def _claim(
        self, worker: Tsid
    ) -> Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto]:
        """보관소 시계의 지금부터 담당 기한만큼 이 작업자가 맡습니다. 갱신이 켜지면 그 TTL, 아니면 `lease_seconds` 를 씁니다."""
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

        Args:
            claimed_at: claim 쓰기를 시작한 `time.monotonic()` 입니다. 첫 확인 예산이 여기서 시작합니다.
        """
        return renewing_lease(
            partial(self._runs.renew_claim, run_id, owner, self._lease_ttl()),
            self._lease_renewal,
            run_id,
            conflict=MeetingRunConflictError,
            claimed_at=claimed_at,
            report=self._report_renewal,
        )

    async def _take_over(
        self,
        run: MeetingAnalysisRunDto,
        rule: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto | None],
    ) -> tuple[MeetingAnalysisRunDto | None, bool]:
        """담당 기한이 지난 실행을 넘겨받습니다. 만료 판정과 넘겨받기는 보관소가 한 트랜잭션에서 합니다.

        Returns:
            실행과, 이 호출이 실제로 넘겨받았는지입니다. 담당 기한이 남았으면 None 입니다.
        """
        if run.status is not MeetingRunStatus.RUNNING:
            return run, False
        locked_running = False

        def change(locked: MeetingAnalysisRunDto, now: datetime) -> MeetingAnalysisRunDto | None:
            nonlocal locked_running
            locked_running = locked.status is MeetingRunStatus.RUNNING
            return rule(locked, now)

        taken = await self._runs.try_update(run.run_id, change)
        if taken is None:
            logger.info(
                "다른 태스크가 도는 회의 분석이라 건드리지 않습니다: run_id=%s owner=%s lease_expires_at=%s",
                run.run_id,
                run.claimed_by,
                run.claimed_until,
            )
            self._report_run_event("busy")
            return None, False
        if not locked_running:
            logger.info("잠그기 전에 다른 태스크가 종결한 회의 분석입니다: run_id=%s", run.run_id)
            return taken, False
        if taken.status is MeetingRunStatus.ACCEPTED:
            logger.warning("끊긴 회의 분석의 남은 영역을 다시 돌립니다: run_id=%s", run.run_id)
            self._report_run_event("takeover_restart")
        else:
            logger.warning("끊긴 회의 분석을 중단으로 종결했습니다: run_id=%s", run.run_id)
            self._report_run_event("takeover_interrupt")
            self._report(taken)
        return taken, True

    async def _generate(
        self,
        run: MeetingAnalysisRunDto,
        owner: Tsid,
        job: MeetingAnalysisJobDto,
        failure: RegionFailureDto | None,
        target: CallbackTarget,
    ) -> MeetingAnalysisRunDto:
        """영역이 정해지는 대로 보관하고, 아직 종결 전이면 정해진 영역을 진행 콜백으로 보냅니다.

        준비 실패로 모든 영역을 닫을 때와 퇴역 영역만 정해졌을 때는 보내지 않습니다.
        """
        async with aclosing(self._generation.generate_regions(job, failure)) as outcomes:
            async for region, outcome in outcomes:
                run = await self._runs.update_region(run.run_id, owner, region, outcome)
                if failure is None and _has_generated_region(run):
                    await self._notify_progress(run, target)
        run = await self._interrupt(run)
        _log_regions(run)
        self._report(run)
        return run

    async def _notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        """진행 콜백을 한 번 보냅니다. 실패해도 생성은 계속합니다."""
        try:
            await self._notifier.notify_progress(run, target)
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "회의 분석 진행 콜백 실패: run_id=%s regions=%s error_type=%s %s",
                run.run_id,
                ",".join(item.region.value for item in run.results),
                type(error).__name__,
                failure_where(error),
            )
            self._report_run_event("progress_failed")

    async def _notify_result(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        await self._notifier.notify(run, target)
        logger.info("회의 분석 결과 전달 완료: run_id=%s", run.run_id)

    @asynccontextmanager
    async def _indexing_alongside(self, inputs: MeetingInputDto) -> AsyncGenerator[None]:
        """보조 전사 색인을 생성·전달과 나란히 돌리고, 블록을 나갈 때 회수합니다. 예외나 취소로 나가면 색인을 접습니다."""
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(self._index_transcript_quietly, inputs)
                yield
        except BaseExceptionGroup as grouped:
            raise unwrap_error(grouped) from None

    async def _index_transcript_quietly(self, inputs: MeetingInputDto) -> None:
        """전사를 색인합니다. 실패해도 분석 결과는 나갑니다."""
        try:
            async with asyncio.timeout(self._indexing_timeout):
                await self._indexing.index_transcript(str(inputs.note_id), inputs.to_transcript())
        except Exception as error:  # noqa: BLE001
            logger.error(
                "전사를 색인하지 못했습니다: note_id=%s error_type=%s %s",
                inputs.note_id,
                type(error).__name__,
                failure_where(error),
            )

    async def _release_after_shutdown(self, run_id: Tsid, owner: Tsid) -> None:
        """종료로 끊긴 실행을 자기 owner 일 때만 새 접수로 되돌립니다. 못 되돌려도 종료를 붙잡지 않습니다."""
        with anyio.CancelScope(shield=True), anyio.move_on_after(SHUTDOWN_CLEANUP_SECONDS):
            try:
                await self._runs.update(run_id, _unclaim(owner))
                logger.info("종료로 끊긴 회의 분석을 접수로 되돌렸습니다: run_id=%s", run_id)
                self._report_released("released")
                return
            except MeetingRunConflictError as error:
                logger.info(
                    "종료로 끊긴 회의 분석은 이미 다른 소유자의 것이라 두었습니다: run_id=%s owner=%s reason=%s",
                    run_id,
                    owner,
                    error,
                )
                self._report_released("conflict")
                return
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "종료로 끊긴 회의 분석을 접수로 못 되돌렸습니다: run_id=%s error_type=%s %s",
                    run_id,
                    type(error).__name__,
                    failure_where(error),
                )
                self._report_released("failed")
                return
        logger.warning("종료로 끊긴 회의 분석을 되돌리다 시간을 넘겼습니다: run_id=%s", run_id)
        self._report_released("timeout")

    async def _interrupt(self, run: MeetingAnalysisRunDto) -> MeetingAnalysisRunDto:
        if run.status is MeetingRunStatus.RUNNING:
            if run.claimed_by is None:
                raise ValueError("실행 중 기록에 소유자가 없습니다")
            run = await self._runs.update(run.run_id, _interrupt(run.claimed_by))
            logger.warning("회의 분석 중단 종결: run_id=%s", run.run_id)
        return run

    def _report(self, run: MeetingAnalysisRunDto) -> None:
        _report_quietly(self._report_regions, run)

    def _report_released(self, outcome: ReleaseOutcome) -> None:
        _report_quietly(self._report_release, outcome)

    def _report_run_event(self, event: RunEvent) -> None:
        _report_quietly(self._report_event, event)

    async def _load(self, run_id: Tsid) -> MeetingAnalysisRunDto:
        run = await self._runs.find_by_id(run_id)
        if run is None:
            raise MeetingRunConflictError("보관된 실행이 없습니다")
        return run

    def _job(self, request: MeetingAnalysisRequestDto) -> MeetingAnalysisJobDto:
        return MeetingAnalysisJobDto(
            request.request_id,
            self._identifier(),
            request.inputs,
            self._input_version(request.inputs),
            request.requested,
            request.callback,
            request.reader,
            language=request.language,
        )


def _has_generated_region(run: MeetingAnalysisRunDto) -> bool:
    """종결 전이고 퇴역 사유가 아닌, 생성이 정한 영역이 하나라도 있는지 봅니다."""
    return run.status is MeetingRunStatus.RUNNING and any(
        item.failure != EVALUATION_RETIRED for item in run.results
    )


def _elapsed_ms(since: datetime, now: datetime) -> int:
    return int((now - since).total_seconds() * 1000)


def _log_regions(run: MeetingAnalysisRunDto) -> None:
    """영역별 성패를 한 줄로 남깁니다."""
    failed = [(item.region.value, item.failure.code) for item in run.results if item.failure]
    succeeded = [item.region.value for item in run.results if item.failure is None]
    if not failed:
        logger.info(
            "회의 분석 종결: run_id=%s request_id=%s succeeded=%d regions=%s",
            run.run_id,
            run.request_id,
            len(succeeded),
            ",".join(succeeded) or "none",
        )
        return
    logger.warning(
        "회의 분석 종결에 실패 영역이 있습니다: run_id=%s request_id=%s note_id=%s succeeded=%d "
        "failed=%d succeeded_regions=%s failures=%s",
        run.run_id,
        run.request_id,
        run.note_id,
        len(succeeded),
        len(failed),
        ",".join(succeeded) or "none",
        ",".join(f"{region}:{code}" for region, code in failed),
    )


def _report_quietly[T](report: Callable[[T], None] | None, value: T) -> None:
    """관측을 부르고 실패는 삼킵니다."""
    if report is None:
        return
    try:
        report(value)
    except Exception as error:
        logger.debug(
            "회의 분석 관측 실패: error_type=%s %s", type(error).__name__, failure_where(error)
        )


def _drop(worker: Tsid) -> Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto]:
    """담당 기한을 지금으로 당겨, 다음 수신이 기다리지 않고 이어받게 합니다."""
    return lambda run, now: run.drop_claim(worker, now)


def _unclaim(worker: Tsid) -> Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto]:
    """우리 종료로 끊긴 실행을 새 접수로 되돌립니다."""
    return lambda run, _: run.unclaim(worker)


def _interrupt(worker: Tsid) -> Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto]:
    """남은 영역을 중단으로 닫습니다."""
    return lambda run, _: run.interrupt(worker)
