import logging
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import replace

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import (
    MeetingAnalysisJob,
    MeetingAnalysisRequest,
    RetainedRegion,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import (
    MeetingRun,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.meeting_analysis import (
    MeetingRegionGeneration,
    MeetingResultNotifier,
)
from heymoa.application.interfaces.meeting_runs import MeetingRuns

__all__ = ["MeetingExecution"]

logger = logging.getLogger(__name__)


class MeetingExecution:
    def __init__(
        self,
        runs: MeetingRuns,
        running: SingleFlight,
        generation: MeetingRegionGeneration,
        notifier: MeetingResultNotifier,
        *,
        identifier_factory: Callable[[], Tsid],
        input_version_factory: Callable[[MeetingInput], str],
    ) -> None:
        self._runs = runs
        self._running = running
        self._generation = generation
        self._notifier = notifier
        self._identifier = identifier_factory
        self._input_version = input_version_factory

    async def accept(self, request: MeetingAnalysisRequest) -> MeetingRun:
        """생성 없이 접수 상태를 반환하며 lock이 풀린 미완료 실행만 종결합니다."""
        job = await self._job(request)
        run = await self._runs.accept(job)
        if run.status is not MeetingRunStatus.RUNNING:
            return run
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run.run_id)
            if acquired:
                run = await self._recover(run)
            return run

    async def execute(self, request: MeetingAnalysisRequest) -> MeetingRun:
        """동일 요청의 생성은 한 번만 시작하며 재전달은 보관 결과를 사용합니다."""
        job = await self._job(request)
        run = await self._runs.accept(job)
        async with self._running.claim(_lock_key(run.run_id)) as acquired:
            run = await self._load(run.run_id)
            if not acquired:
                return run
            run = await self._recover(run)
            if run.status is MeetingRunStatus.ACCEPTED:
                run = await self._generate(replace(job, run_id=run.run_id))
            await self._notifier.notify(run, request.callback)
            logger.info("회의 분석 결과 전달 완료: run_id=%s", run.run_id)
            return run

    async def _generate(self, job: MeetingAnalysisJob) -> MeetingRun:
        owner = self._identifier()
        run = await self._runs.start(job.run_id, owner)
        logger.info("회의 분석 실행 시작: run_id=%s", run.run_id)
        async with aclosing(self._generation.generate(job)) as outcomes:
            async for region, outcome in outcomes:
                run = await self._runs.save_region(run.run_id, owner, region, outcome)
        # 생성 스트림이 일찍 끝나도 누락을 성공으로 읽지 않습니다.
        return await self._recover(run)

    async def _recover(self, run: MeetingRun) -> MeetingRun:
        if run.status is MeetingRunStatus.RUNNING:
            if run.owner is None:
                raise ValueError("실행 중 기록에 소유자가 없습니다")
            run = await self._runs.interrupt(run.run_id, run.owner)
            logger.info("회의 분석 중단 종결: run_id=%s", run.run_id)
        return run

    async def _load(self, run_id: Tsid) -> MeetingRun:
        run = await self._runs.load(run_id)
        if run is None:
            raise MeetingRunConflictError("보관된 실행이 없습니다")
        return run

    async def _job(self, request: MeetingAnalysisRequest) -> MeetingAnalysisJob:
        version = self._input_version(request.inputs)
        retained = await self._retained(request, version)
        return MeetingAnalysisJob(
            request.request_id,
            self._identifier(),
            request.inputs,
            version,
            request.requested,
            request.callback,
            request.previous_run_id,
            retained,
        )

    async def _retained(
        self, request: MeetingAnalysisRequest, version: str
    ) -> tuple[RetainedRegion, ...]:
        if request.previous_run_id is None:
            return ()
        previous = await self._load(request.previous_run_id)
        if (previous.note_id, previous.project_id) != (
            request.inputs.note_id,
            request.inputs.project_id,
        ):
            raise MeetingRunConflictError("이전 실행의 회의·프로젝트가 다릅니다")
        if previous.status is not MeetingRunStatus.TERMINAL:
            raise MeetingRunConflictError("이전 실행을 종결한 뒤 재생성해야 합니다")
        if previous.input_version != version:
            # 이전 실행이 갖고 있던 영역이 낡은 입력의 결과로 남지 않게 합니다. 서버가 아직
            # 요청하지 않는 영역(SUMMARY)까지 강제하지는 않습니다.
            stale = previous.requested | {item.region for item in previous.retained}
            if not stale <= request.requested:
                raise MeetingRunConflictError(
                    "입력이 바뀌면 이전 실행의 영역을 전부 새로 요청해야 합니다"
                )
            return ()
        references = {item.region: item for item in previous.retained}
        references.update(
            (item.region, RetainedRegion(item.region, previous.run_id, item.version))
            for item in previous.results
            if item.version is not None
        )
        return tuple(
            references[region]
            for region in AnalysisRegion
            if region in references and region not in request.requested
        )


def _lock_key(run_id: Tsid) -> str:
    return f"meeting-analysis:{run_id}"
