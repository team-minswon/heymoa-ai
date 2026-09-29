import asyncio
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import anyio
import pytest

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJob, ProjectFailure
from heymoa.application.dto.project_analysis.report import ProjectStageReport
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import RunLeasePolicy
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns
from heymoa.infrastructure.persistence.project_archive import input_version
from tests.doubles.ports import Running
from tests.factories.policies import RUN_LEASE
from tests.integration import test_project_analysis_runs as storage

factory = storage.factory
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot


class Generation:
    def __init__(self) -> None:
        self.calls = 0
        self.entered = anyio.Event()
        self.release: anyio.Event | None = None

    async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
        self.calls += 1
        self.entered.set()
        if self.release:
            await self.release.wait()
        return ProjectSummary((), "원본", "근거 부족")


class Notifier:
    def __init__(self) -> None:
        self.runs: list[ProjectRun] = []
        self.fail = False

    async def notify(self, run: ProjectRun, target: CallbackTarget) -> None:
        self.runs.append(run)
        if self.fail:
            raise OSError("ACK 유실")


def build(
    factory: Any,
    generation: Generation,
    notifier: Notifier,
    report_stage: Callable[[ProjectStageReport], None] | None = None,
    monotonic: Callable[[], float] = time.perf_counter,
    lease: RunLeasePolicy = RUN_LEASE,
    runs: PgProjectRuns | None = None,
) -> ProjectExecution:
    return ProjectExecution(
        runs or PgProjectRuns(factory),
        Running(),
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        lease=lease,
        report_stage=report_stage,
        monotonic=monotonic,
    )


async def test_재전달은_새_모델_호출_없이_종결_본문을_보냅니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(factory, generation, notifier)
    accepted = await service.accept(job.request)
    assert accepted.status is ProjectRunStatus.ACCEPTED and generation.calls == 0
    first = await service.execute(job.request)
    assert await service.execute(job.request) == first
    assert generation.calls == 1 and notifier.runs == [first, first]


async def test_ACK_유실도_새_생성을_유발하지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(factory, generation, notifier)
    notifier.fail = True
    with pytest.raises(OSError):
        await service.execute(job.request)
    notifier.fail = False
    result = await service.execute(job.request)
    assert notifier.runs == [result, result] and generation.calls == 1


async def test_임대가_지난_미완료_실행은_접수에서_중단을_알립니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, new_tsid(), datetime.now(UTC) - timedelta(seconds=1))
    generation, notifier = Generation(), Notifier()
    service = build(factory, generation, notifier)
    terminal = await service.accept(job.request)
    assert terminal.result is not None and terminal.result.failure is not None
    assert terminal.result.failure.code == "EXECUTION_INTERRUPTED"
    assert await service.execute(job.request) == terminal and generation.calls == 0


async def test_새_요청만_종결_뒤_재생성을_진행합니다(factory: Any, job: ProjectAnalysisJob) -> None:
    generation, notifier = Generation(), Notifier()
    service = build(factory, generation, notifier)
    original = await service.execute(job.request)
    request = replace(job.request, request_id=new_tsid())
    next_run = await service.execute(request)
    assert next_run.run_id != original.run_id
    assert generation.calls == 2


async def test_동시_재접수는_진행_중_실행을_중단하지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    generation, notifier = Generation(), Notifier()
    generation.release = anyio.Event()
    service = build(factory, generation, notifier)
    async with anyio.create_task_group() as group:
        group.start_soon(service.execute, job.request)
        await generation.entered.wait()
        try:
            assert (await service.accept(job.request)).status is ProjectRunStatus.RUNNING
            assert (await service.execute(job.request)).status is ProjectRunStatus.RUNNING
        finally:
            generation.release.set()
    assert generation.calls == 1 and len(notifier.runs) == 1


async def test_생성_도중_취소된_실행은_재접수에서_실패로_종결합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    generation, notifier = Generation(), Notifier()
    generation.release = anyio.Event()
    service = build(factory, generation, notifier)
    async with anyio.create_task_group() as group:
        group.start_soon(service.execute, job.request)
        await generation.entered.wait()
        group.cancel_scope.cancel()
    with anyio.fail_after(5):
        recovered = await service.accept(job.request)
        await service.execute(job.request)
    assert (
        recovered.status,
        recovered.result.failure.code if recovered.result and recovered.result.failure else None,
        generation.calls,
        notifier.runs,
    ) == (ProjectRunStatus.TERMINAL, "EXECUTION_INTERRUPTED", 1, [recovered])


async def test_callback_도중_취소해도_보관된_성공을_재전달합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    entered = anyio.Event()
    release = anyio.Event()

    class InterruptedNotifier(Notifier):
        async def notify(self, run: ProjectRun, target: CallbackTarget) -> None:
            await super().notify(run, target)
            entered.set()
            await release.wait()

    generation, notifier = Generation(), InterruptedNotifier()
    service = build(factory, generation, notifier)
    async with anyio.create_task_group() as group:
        group.start_soon(service.execute, job.request)
        await entered.wait()
        group.cancel_scope.cancel()
    first = notifier.runs[0]
    release.set()
    with anyio.fail_after(5):
        recovered = await service.execute(job.request)
    assert (recovered, generation.calls, notifier.runs) == (first, 1, [first, first])


async def test_실패_결과의_생성과_정상_callback을_구분해_관측합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    class FailedGeneration(Generation):
        async def generate(self, job: ProjectAnalysisJob) -> ProjectFailure:
            return ProjectFailure("NEW_SOURCE_REQUIRED", "private-source-detail")

    reports: list[ProjectStageReport] = []
    service = build(
        factory, FailedGeneration(), Notifier(), reports.append, count(0, 0.125).__next__
    )
    run = await service.execute(job.request)
    first = tuple(reports)
    await service.execute(job.request)
    stages = {report.stage: report for report in first}
    assert (
        stages["generation"].outcome,
        stages["generation"].error_type,
        stages["callback"].outcome,
        stages["save_result"].outcome,
        {report.run_id for report in reports},
        {report.elapsed_ms for report in reports},
        sum(report.stage == "generation" for report in reports),
        sum(report.stage == "callback" for report in reports),
        "private-source-detail" in repr(reports),
    ) == (
        "failure",
        "NEW_SOURCE_REQUIRED",
        "success",
        "success",
        {run.run_id},
        {125.0},
        1,
        2,
        False,
    )


@pytest.mark.parametrize("error", [OSError("private-error-detail"), asyncio.CancelledError()])
async def test_callback_실패와_취소를_성공과_구분합니다(
    factory: Any, job: ProjectAnalysisJob, error: BaseException
) -> None:
    class FailedNotifier(Notifier):
        async def notify(self, run: ProjectRun, target: CallbackTarget) -> None:
            raise error

    reports: list[ProjectStageReport] = []
    service = build(factory, Generation(), FailedNotifier(), reports.append)
    with pytest.raises(type(error)):
        await service.execute(job.request)
    report = reports[-1]
    assert report.stage == "callback"
    assert report.outcome == (
        "cancelled" if isinstance(error, asyncio.CancelledError) else "failure"
    )
    assert report.error_type == type(error).__name__
    assert "private-error-detail" not in repr(reports)


async def test_관측_실패가_종결_보관과_재전달을_깨지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    def fail(report: ProjectStageReport) -> None:
        raise RuntimeError("observer unavailable")

    generation, notifier = Generation(), Notifier()
    service = build(factory, generation, notifier, fail)
    run = await service.execute(job.request)
    assert await service.execute(job.request) == run
    assert generation.calls == 1 and notifier.runs == [run, run]


async def test_임대가_남은_미완료_실행은_접수에서_건드리지_않습니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, new_tsid(), datetime.now(UTC) + timedelta(seconds=60))
    generation = Generation()
    service = build(factory, generation, Notifier())

    run = await service.execute(job.request)

    assert (run.status, generation.calls) == (ProjectRunStatus.RUNNING, 0)


async def test_생성이_실패하면_그_자리에서_임대를_놓아_재접수가_곧바로_종결합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    class Broken(Generation):
        async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
            raise RuntimeError("모델 경로가 깨졌습니다")

    with pytest.raises(RuntimeError):
        await build(factory, Broken(), Notifier()).execute(job.request)

    run = await build(factory, Generation(), Notifier()).accept(job.request)
    assert run.status is ProjectRunStatus.TERMINAL


async def test_생성이_길어지면_도는_동안_임대를_연장합니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    class Renewing(PgProjectRuns):
        renewed = anyio.Event()

        async def renew_lease(
            self, run_id: Tsid, owner: Tsid, lease_expires_at: datetime
        ) -> ProjectRun:
            run = await super().renew_lease(run_id, owner, lease_expires_at)
            self.renewed.set()
            return run

    runs = Renewing(factory)

    class Slow(Generation):
        async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
            with anyio.fail_after(5):
                await runs.renewed.wait()
            return await super().generate(job)

    lease = RunLeasePolicy(seconds=60, renew_every_seconds=0.05)
    run = await build(factory, Slow(), Notifier(), lease=lease, runs=runs).execute(job.request)

    assert run.status is ProjectRunStatus.TERMINAL
