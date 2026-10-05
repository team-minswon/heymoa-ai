"""큐로 온 프로젝트 분석 실행 — 실행 담당·재전달·끊긴 실행 재시작 (APP-786).

결과를 보냈는지를 돌려주어 소비자가 그때만 메시지를 지웁니다. 끊긴 실행은 한 번 처음부터 다시 돌고,
종료로 취소된 실행은 그 한 번을 쓰지 않고 접수로 돌아갑니다.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import anyio
import httpx
import pytest

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJobDto, ProjectFailureDto
from heymoa.application.dto.project_analysis.report import ProjectStageReportDto
from heymoa.application.dto.project_analysis.run import (
    ProjectAnalysisRunDto,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.project_analysis.project_execution_service import (
    ProjectExecutionService,
)
from heymoa.application.services.run_claims import RenewalOutcome, RunEvent
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.project_analysis_run_dao import ProjectAnalysisRunDao
from heymoa.infrastructure.persistence.runs.project_archive import input_version
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from tests.doubles.run_claims import claim, drop, drops, reclaim_expired, releases, renews
from tests.factories.policies import RUN_LEASE
from tests.integration import test_project_analysis_runs as storage

factory = storage.factory
database = storage.database
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot

REQUESTED_AT = datetime(2026, 10, 1, 10, tzinfo=UTC)


class Generation:
    def __init__(self) -> None:
        self.calls = 0
        self.entered = anyio.Event()
        self.release: anyio.Event | None = None

    async def generate(self, job: ProjectAnalysisJobDto) -> ProjectSummaryDto | ProjectFailureDto:
        self.calls += 1
        self.entered.set()
        if self.release:
            await self.release.wait()
        return ProjectSummaryDto((), "원본", "근거 부족")


class Crashing(Generation):
    async def generate(self, job: ProjectAnalysisJobDto) -> ProjectSummaryDto | ProjectFailureDto:
        self.calls += 1
        raise RuntimeError("process stopped")


class Notifier:
    def __init__(self) -> None:
        self.runs: list[ProjectAnalysisRunDto] = []
        self.targets: list[CallbackTarget] = []
        self.fail = False

    async def notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
        self.runs.append(run)
        self.targets.append(target)
        if self.fail:
            raise OSError("ACK 유실")


def build(
    database: TransactionRunner,
    generation: Generation,
    notifier: Notifier,
    report_stage: Callable[[ProjectStageReportDto], None] | None = None,
    monotonic: Callable[[], float] = time.perf_counter,
    runs: ProjectAnalysisRunDao | None = None,
    lease_seconds: float = RUN_LEASE,
    report_event: Callable[[RunEvent], None] | None = None,
    lease_renewal: LeaseRenewalPolicy | None = None,
    report_renewal: Callable[[RenewalOutcome, float | None], None] | None = None,
) -> ProjectExecutionService:
    return ProjectExecutionService(
        runs or ProjectAnalysisRunDao(database),
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        lease_seconds=lease_seconds,
        lease_renewal=lease_renewal,
        report_stage=report_stage,
        report_event=report_event,
        report_renewal=report_renewal,
        monotonic=monotonic,
    )


async def test_새_요청은_생성하고_전달한_뒤_참입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)

    assert await service.execute_queued(job.request, REQUESTED_AT) is True

    run = await ProjectAnalysisRunDao(database).get_or_create(job)
    assert (run.status, generation.calls, notifier.runs) == (
        ProjectRunStatus.TERMINAL,
        1,
        [run],
    )


async def test_다른_태스크의_담당이_남았으면_생성도_전달도_없이_거짓입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(new_tsid(), 60))
    generation, notifier = Generation(), Notifier()

    assert (
        await build(database, generation, notifier).execute_queued(job.request, REQUESTED_AT)
        is False
    )

    assert (generation.calls, notifier.runs) == (0, [])


async def test_종결한_요청은_모델을_다시_부르지_않고_보관_결과를_다시_보내고_참입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)
    await service.execute_queued(job.request, REQUESTED_AT)

    assert await service.execute_queued(job.request, REQUESTED_AT) is True

    assert generation.calls == 1
    assert len(notifier.runs) == 2 and notifier.runs[0] == notifier.runs[1]


async def test_전달이_실패하면_예외를_올리고_다시_받으면_생성_없이_다시_보냅니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)
    notifier.fail = True
    with pytest.raises(OSError, match="ACK 유실"):
        await service.execute_queued(job.request, REQUESTED_AT)
    notifier.fail = False

    assert await service.execute_queued(job.request, REQUESTED_AT) is True

    assert generation.calls == 1 and len(notifier.runs) == 2


async def test_server_에_본문이_없어도_보관된_종결_결과를_같은_주소로_다시_보냅니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)
    await service.execute_queued(job.request, REQUESTED_AT)

    assert await service.resend_archived(job.request.request_id, _target) is True

    assert generation.calls == 1 and notifier.runs[0] == notifier.runs[1]
    assert notifier.targets[-1] == CallbackTarget(job.request.callback.url, "token")


async def test_종결하지_않았거나_없는_실행은_server_에_본문이_없으면_보내지_않고_지웁니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(new_tsid(), RUN_LEASE))
    notifier = Notifier()
    service = build(database, Generation(), notifier)

    assert await service.resend_archived(job.request.request_id, _target) is True
    assert await service.resend_archived(new_tsid(), _target) is True

    assert notifier.runs == []


def _target(url: str) -> CallbackTarget | None:
    return CallbackTarget(url, "token")


async def test_새_요청_식별자는_종결_뒤에도_새로_생성합니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)
    await service.execute_queued(job.request, REQUESTED_AT)

    await service.execute_queued(replace(job.request, request_id=new_tsid()), REQUESTED_AT)

    assert generation.calls == 2
    assert notifier.runs[0].run_id != notifier.runs[1].run_id


async def test_끊긴_실행은_처음부터_한_번_다시_돕니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(new_tsid(), -1))
    generation, notifier = Generation(), Notifier()

    assert await build(database, generation, notifier).execute_queued(job.request, REQUESTED_AT)

    [run] = notifier.runs
    assert generation.calls == 1
    assert run.run_id == job.run_id and run.status is ProjectRunStatus.TERMINAL
    assert run.result is not None and run.result.failure is None


async def test_두_번째로_끊기면_중단으로_종결해_보냅니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(new_tsid(), -1))
    assert await runs.try_update(job.run_id, reclaim_expired) is not None
    await runs.update(job.run_id, claim(new_tsid(), -1))
    generation, notifier = Generation(), Notifier()

    assert await build(database, generation, notifier).execute_queued(job.request, REQUESTED_AT)

    [run] = notifier.runs
    assert generation.calls == 0, "다시 돌리는 것은 한 번뿐입니다"
    assert run.result is not None and run.result.failure is not None
    assert run.result.failure.code == "EXECUTION_INTERRUPTED"


async def test_생성이_실패하면_그_자리에서_담당을_놓아_다음_수신이_곧바로_다시_돕니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    with pytest.raises(RuntimeError, match="process stopped"):
        await build(database, Crashing(), Notifier()).execute_queued(job.request, REQUESTED_AT)
    generation, notifier = Generation(), Notifier()

    assert await build(database, generation, notifier).execute_queued(job.request, REQUESTED_AT)

    assert generation.calls == 1 and len(notifier.runs) == 1


async def test_담당을_못_놓아도_원래_예외를_올리고_WARNING_을_남깁니다(
    database: TransactionRunner,
    factory: Any,
    job: ProjectAnalysisJobDto,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class StuckDrop(ProjectAnalysisRunDao):
        async def update(
            self,
            run_id: Tsid,
            change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto],
        ) -> ProjectAnalysisRunDto:
            before = await self.find_by_id(run_id)
            if before is not None and drops(before, change):
                raise OSError("db down")
            return await super().update(run_id, change)

    service = build(database, Crashing(), Notifier(), runs=StuckDrop(database))
    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError, match="process stopped"):
        await service.execute_queued(job.request, REQUESTED_AT)

    assert "담당을 못 놓았습니다" in caplog.text and "where=" in caplog.text


async def _cancel_mid_run(
    service: ProjectExecutionService, generation: Generation, job: ProjectAnalysisJobDto
) -> None:
    generation.entered = anyio.Event()
    generation.release = anyio.Event()
    task = asyncio.create_task(service.execute_queued(job.request, REQUESTED_AT))
    await generation.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    generation.release = None


async def test_종료로_취소된_실행은_재시작_횟수를_쓰지_않고_접수로_돌아갑니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation = Generation()
    service = build(database, generation, Notifier())

    await _cancel_mid_run(service, generation, job)

    run = await ProjectAnalysisRunDao(database).get_or_create(job)
    assert (run.status, run.claimed_by, run.restarted) == (ProjectRunStatus.ACCEPTED, None, False)


async def test_두_번_연달아_종료돼도_다음_수신은_결과를_냅니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier)
    await _cancel_mid_run(service, generation, job)
    await _cancel_mid_run(service, generation, job)

    assert await service.execute_queued(job.request, REQUESTED_AT) is True

    [run] = notifier.runs
    assert run.result is not None and run.result.failure is None


async def test_인수된_뒤_종료되면_현재_소유자의_실행을_그대로_두고_release_를_셉니다(
    database: TransactionRunner,
    factory: Any,
    job: ProjectAnalysisJobDto,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """담당 길이를 음수로 두어 시작하자마자 만료된 실행을 다른 owner 가 넘겨받은 모양입니다."""
    runs = ProjectAnalysisRunDao(database)
    generation = Generation()
    reports: list[ProjectStageReportDto] = []
    service = build(database, generation, Notifier(), reports.append, lease_seconds=-1)
    generation.release = anyio.Event()
    task = asyncio.create_task(service.execute_queued(job.request, REQUESTED_AT))
    await generation.entered.wait()
    started = await runs.find_by_request_id(job.request.request_id)
    assert started is not None
    assert await runs.try_update(started.run_id, reclaim_expired) is not None
    taken = await runs.update(started.run_id, claim(new_tsid(), RUN_LEASE))

    task.cancel()
    with caplog.at_level(logging.INFO), pytest.raises(asyncio.CancelledError):
        await task

    assert await runs.find_by_id(started.run_id) == taken
    [release] = [report for report in reports if report.stage == "release"]
    assert (release.outcome, release.error_type) == ("failure", "ProjectRunConflictError")
    assert "다른 소유자" in caplog.text and "못 되돌렸습니다" not in caplog.text


async def test_종료_정리가_실패하면_WARNING_만_남기고_취소를_올립니다(
    database: TransactionRunner,
    factory: Any,
    job: ProjectAnalysisJobDto,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenRelease(ProjectAnalysisRunDao):
        async def update(
            self,
            run_id: Tsid,
            change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto],
        ) -> ProjectAnalysisRunDto:
            before = await self.find_by_id(run_id)
            if before is not None and releases(before, change):
                raise OSError("db down")
            return await super().update(run_id, change)

    runs = BrokenRelease(database)
    generation = Generation()
    service = build(database, generation, Notifier(), runs=runs)

    with caplog.at_level(logging.WARNING):
        await _cancel_mid_run(service, generation, job)

    run = await runs.get_or_create(job)
    assert (run.status, run.is_claimed(datetime.now(UTC))) == (ProjectRunStatus.RUNNING, True), (
        "못 되돌렸으니 다음 수신이 담당 기한 만료 뒤에 끊긴 실행으로 넘겨받습니다"
    )
    assert "OSError" in caplog.text


@pytest.mark.parametrize("step", ["start", "save_result"])
async def test_다른_태스크가_먼저_넘겨받았으면_전달_없이_거짓입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, step: str
) -> None:
    class Taken(ProjectAnalysisRunDao):
        async def update(
            self,
            run_id: Tsid,
            change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto],
        ) -> ProjectAnalysisRunDto:
            if step == "start":
                raise ProjectRunConflictError("다른 태스크가 먼저 시작")
            return await super().update(run_id, change)

        async def update_result(
            self, run_id: Tsid, owner: Tsid, result: Any
        ) -> ProjectAnalysisRunDto:
            if step == "save_result":
                raise ProjectRunConflictError("다른 태스크가 넘겨받음")
            return await super().update_result(run_id, owner, result)

    notifier = Notifier()
    service = build(database, Generation(), notifier, runs=Taken(database))

    assert await service.execute_queued(job.request, REQUESTED_AT) is False

    assert notifier.runs == []


async def test_실패_결과의_생성과_정상_callback을_구분해_관측합니다(
    database: TransactionRunner, job: ProjectAnalysisJobDto
) -> None:
    class FailedGeneration(Generation):
        async def generate(self, job: ProjectAnalysisJobDto) -> ProjectFailureDto:
            return ProjectFailureDto("NEW_SOURCE_REQUIRED", "private-source-detail")

    reports: list[ProjectStageReportDto] = []
    service = build(
        database, FailedGeneration(), Notifier(), reports.append, count(0, 0.125).__next__
    )
    await service.execute_queued(job.request, REQUESTED_AT)
    first = tuple(reports)
    await service.execute_queued(job.request, REQUESTED_AT)
    stages = {report.stage: report for report in first}

    assert (
        stages["generation"].outcome,
        stages["generation"].error_type,
        stages["callback"].outcome,
        stages["save_result"].outcome,
        sum(report.stage == "generation" for report in reports),
        sum(report.stage == "callback" for report in reports),
        "private-source-detail" in repr(reports),
    ) == ("failure", "NEW_SOURCE_REQUIRED", "success", "success", 1, 2, False)


@pytest.mark.parametrize("error", [OSError("private-error-detail"), asyncio.CancelledError()])
async def test_callback_실패와_취소를_성공과_구분합니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, error: BaseException
) -> None:
    class FailedNotifier(Notifier):
        async def notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
            raise error

    reports: list[ProjectStageReportDto] = []
    service = build(database, Generation(), FailedNotifier(), reports.append)
    with pytest.raises(type(error)):
        await service.execute_queued(job.request, REQUESTED_AT)

    [report] = [r for r in reports if r.stage == "callback"]
    assert (report.stage, report.outcome, report.error_type) == (
        "callback",
        "cancelled" if isinstance(error, asyncio.CancelledError) else "failure",
        type(error).__name__,
    )
    assert "private-error-detail" not in repr(reports)


async def test_관측_실패가_종결_보관과_재전달을_깨지_않습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    def fail(report: ProjectStageReportDto) -> None:
        raise RuntimeError("observer unavailable")

    generation, notifier = Generation(), Notifier()
    service = build(database, generation, notifier, fail)

    assert await service.execute_queued(job.request, REQUESTED_AT) is True
    assert await service.execute_queued(job.request, REQUESTED_AT) is True

    assert generation.calls == 1 and len(notifier.runs) == 2


def _server_answering(status: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status)))


@pytest.mark.parametrize("status", [400, 404, 409])
async def test_다시_보내도_같은_거절이면_종결로_두고_메시지를_닫습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, status: int
) -> None:
    generation = Generation()
    async with _server_answering(status) as client:
        service = build(database, generation, HttpProjectResultNotifier(client))  # type: ignore[arg-type]

        assert await service.execute_queued(job.request, REQUESTED_AT) is True
        assert await service.execute_queued(job.request, REQUESTED_AT) is True

    run = await ProjectAnalysisRunDao(database).get_or_create(job)
    assert (run.status, generation.calls) == (ProjectRunStatus.TERMINAL, 1)


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_거절이_아닌_실패는_예외로_올려_메시지를_남깁니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, status: int
) -> None:
    async with _server_answering(status) as client:
        service = build(database, Generation(), HttpProjectResultNotifier(client))  # type: ignore[arg-type]
        with pytest.raises(httpx.HTTPStatusError):
            await service.execute_queued(job.request, REQUESTED_AT)


async def test_담당이_남으면_busy_지나면_재시작_인수를_사건으로_셉니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    dead = new_tsid()
    await runs.update(job.run_id, claim(dead, 60))
    events: list[RunEvent] = []
    service = build(database, Generation(), Notifier(), report_event=events.append)

    await service.execute_queued(job.request, REQUESTED_AT)
    await runs.update(job.run_id, drop(dead))
    await service.execute_queued(job.request, REQUESTED_AT)

    assert events == ["busy", "takeover_restart"]


async def test_두_번째로_끊긴_실행의_중단_인수를_사건으로_세고_재배달로는_세지_않습니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    """중단으로 막 닫은 결과는 처음 보내는 것입니다. `callback_resent` 까지 세면 재배달이 부풀립니다."""
    runs = ProjectAnalysisRunDao(database)
    await runs.get_or_create(job)
    first, second = new_tsid(), new_tsid()
    await runs.update(job.run_id, claim(first, 60))
    await runs.update(job.run_id, drop(first))
    await runs.try_update(job.run_id, reclaim_expired)  # 한 번 다시 돌린 모양(restarted)
    await runs.update(job.run_id, claim(second, 60))
    await runs.update(job.run_id, drop(second))
    events: list[RunEvent] = []
    notifier = Notifier()

    await build(database, Generation(), notifier, report_event=events.append).execute_queued(
        job.request, REQUESTED_AT
    )

    assert (events, [run.status for run in notifier.runs]) == (
        ["takeover_interrupt"],
        [ProjectRunStatus.TERMINAL],
    )


async def test_사건_관측이_예외를_던져도_재배달은_결과를_보냅니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    def broken(event: RunEvent) -> None:
        raise RuntimeError("meter down")

    notifier = Notifier()
    service = build(database, Generation(), notifier, report_event=broken)
    await service.execute_queued(job.request, REQUESTED_AT)

    assert (
        await service.execute_queued(job.request, REQUESTED_AT) is True and len(notifier.runs) == 2
    )


async def test_종결_결과의_재배달을_사건으로_셉니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    events: list[RunEvent] = []
    service = build(database, Generation(), Notifier(), report_event=events.append)
    await service.execute_queued(job.request, REQUESTED_AT)

    await service.execute_queued(job.request, REQUESTED_AT)

    assert events == ["callback_resent"]


async def test_시작과_종결_로그에_요청_ID_를_남깁니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto, caplog: Any
) -> None:
    with caplog.at_level(logging.INFO):
        await build(database, Generation(), Notifier()).execute_queued(job.request, REQUESTED_AT)

    lines = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith(("프로젝트 분석 실행 시작", "프로젝트 분석 종결"))
    ]
    assert len(lines) == 2 and all(f"request_id={job.request.request_id}" in line for line in lines)


RENEWAL = LeaseRenewalPolicy(ttl_seconds=1.0, every_seconds=0.2)


async def test_갱신_중_다른_owner_가_인수하면_생성을_취소하고_거짓입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    """넘겨받힌 소유자의 다음 갱신이 Conflict 로 막혀 생성이 끊깁니다. 결과 쓰기는 어차피 막힙니다."""
    runs = ProjectAnalysisRunDao(database)
    generation, notifier = Generation(), Notifier()
    generation.release = anyio.Event()
    outcomes: list[RenewalOutcome] = []
    service = build(
        database,
        generation,
        notifier,
        lease_renewal=RENEWAL,
        report_renewal=lambda outcome, _interval: outcomes.append(outcome),
    )
    running = asyncio.create_task(service.execute_queued(job.request, REQUESTED_AT))
    await generation.entered.wait()
    row = await runs.get_or_create(job)
    assert row.claimed_by is not None
    await runs.update(row.run_id, drop(row.claimed_by))
    assert await runs.try_update(row.run_id, reclaim_expired) is not None

    delivered = await running

    assert (delivered, notifier.runs, outcomes[-1]) == (False, [], "lost")


async def test_갱신이_켜진_claim_은_갱신_TTL_로_적힙니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    runs = ProjectAnalysisRunDao(database)
    generation = Generation()
    generation.release = anyio.Event()
    running = asyncio.create_task(
        build(database, generation, Notifier(), lease_renewal=RENEWAL).execute_queued(
            job.request, REQUESTED_AT
        )
    )
    await generation.entered.wait()
    row = await runs.get_or_create(job)
    generation.release.set()
    await running

    assert row.claimed_until is not None
    assert row.claimed_until - datetime.now(UTC) < timedelta(seconds=RENEWAL.ttl_seconds + 1)


class _RenewBroken(ProjectAnalysisRunDao):
    """담당 기한을 늘리는 쓰기만 실패합니다 — DB 만 끊긴 일꾼의 모양입니다."""

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto],
    ) -> ProjectAnalysisRunDto:
        before = await self.find_by_id(run_id)
        if before is not None and renews(before, change):
            raise OSError("db down")
        return await super().update(run_id, change)


async def test_갱신_쓰기가_연속_실패해_허용을_넘기면_생성을_취소하고_거짓입니다(
    database: TransactionRunner, factory: Any, job: ProjectAnalysisJobDto
) -> None:
    """확인 불가를 소유권 상실과 다른 길로 보내면 예외가 올라 메시지가 재시도 횟수를 씁니다."""
    generation, notifier = Generation(), Notifier()
    generation.release = anyio.Event()
    outcomes: list[RenewalOutcome] = []
    service = build(
        database,
        generation,
        notifier,
        runs=_RenewBroken(database),
        lease_renewal=RENEWAL,
        report_renewal=lambda outcome, _interval: outcomes.append(outcome),
    )

    delivered = await service.execute_queued(job.request, REQUESTED_AT)

    assert (delivered, notifier.runs, outcomes[-1]) == (False, [], "unconfirmed")
