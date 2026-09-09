from dataclasses import replace
from typing import Any

import anyio
import pytest

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.job import ProjectAnalysisJob, ProjectFailure
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns
from heymoa.infrastructure.persistence.project_archive import input_version
from tests.integration import test_project_analysis_runs as storage

factory = storage.factory
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot
meeting = storage.meeting


class Generation:
    def __init__(self) -> None:
        self.calls = 0
        self.entered = anyio.Event()
        self.release: anyio.Event | None = None

    async def generate(
        self, job: ProjectAnalysisJob
    ) -> ProjectComparison | ProjectSummary | ProjectFailure:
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


def build(factory: Any, generation: Generation, notifier: Notifier) -> ProjectExecution:
    return ProjectExecution(
        PgProjectRuns(factory),
        PgSingleFlight(factory.kw["bind"]),
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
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


async def test_lock_없는_미완료_실행은_접수에서_중단을_알립니다(
    factory: Any, job: ProjectAnalysisJob
) -> None:
    runs = PgProjectRuns(factory)
    await runs.accept(job)
    await runs.start(job.run_id, new_tsid())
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
    request = replace(job.request, request_id=new_tsid(), previous_run_id=original.run_id)
    next_run = await service.execute(request)
    assert next_run.previous_run_id == original.run_id and next_run.run_id != original.run_id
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
