import asyncio
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from typing import Any

import anyio
import pytest
from sqlalchemy import event

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.job import (
    MeetingAnalysisJobDto,
    MeetingAnalysisRequestDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDraftsDto,
    EvaluationResultDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.transcript_search import TranscriptIndexer
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.domain.entities.transcript import Transcript
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from tests.doubles.ports import (
    EmptyAgendas,
    EmptyProjects,
    NoRelations,
    UnreachableProjects,
    idle_indexing,
)
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_analysis_runs as storage

# 같은 Postgres 수명과 원본 fixture로 저장·lock·실행 재진입을 함께 검증합니다.
factory = storage.factory
database = storage.database
meeting = storage.meeting
job = storage.job


class Generation:
    def __init__(self) -> None:
        self.calls: list[tuple[Tsid, AnalysisRegion]] = []
        self.crash = False
        self.short = False
        self.entered = anyio.Event()
        self.release: anyio.Event | None = None
        self.closed = False

    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
        return None

    async def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[
        tuple[
            AnalysisRegion,
            RegionSuccessDto[RelationResultDto | EvaluationResultDto] | RegionFailureDto,
        ]
    ]:
        try:
            for region in AnalysisRegion:
                if region not in job.requested:
                    continue
                self.calls.append((job.run_id, region))
                self.entered.set()
                if self.release is not None:
                    await self.release.wait()
                if region is AnalysisRegion.EVALUATION:
                    if self.crash:
                        raise RuntimeError("process stopped")
                    if self.short:
                        return
                    yield region, RegionFailureDto("EVALUATION_FAILED", "평가에 실패했습니다.")
                else:
                    yield region, RegionSuccessDto(Tsid(902), RelationResultDto((), ()))
        finally:
            self.closed = True


class Notifier:
    def __init__(self, runs: MeetingAnalysisRunDao) -> None:
        self.runs = runs
        self.calls: list[tuple[MeetingAnalysisRunDto, CallbackTarget]] = []
        self.fail = False

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        assert await self.runs.find_by_id(run.run_id) == run
        assert run.status is MeetingRunStatus.TERMINAL
        self.calls.append((run, target))
        if self.fail:
            raise OSError("ACK lost")


@pytest.fixture
def request_body(job: MeetingAnalysisJobDto) -> MeetingAnalysisRequestDto:
    return MeetingAnalysisRequestDto(
        job.request_id,
        job.inputs,
        job.requested,
        job.callback,
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


class Indexing:
    """보조 전사 색인입니다. `seconds` 동안 돈 뒤 끝나고, `error` 가 있으면 그때 실패합니다."""

    def __init__(self, seconds: float = 0.0, error: Exception | None = None) -> None:
        self.seconds = seconds
        self.error = error
        self.started = anyio.Event()
        self.finished = False
        self.cancelled = False

    async def index_transcript(self, note_id: str, transcript: Transcript) -> int:
        self.started.set()
        try:
            await anyio.sleep(self.seconds)
        except anyio.get_cancelled_exc_class():
            self.cancelled = True
            raise
        if self.error is not None:
            raise self.error
        self.finished = True
        return 0


def _execution(
    database: TransactionRunner,
    indexing: TranscriptIndexer,
    timeout: float = 60.0,
    report_regions: Callable[[MeetingAnalysisRunDto], None] | None = None,
) -> tuple[MeetingExecutionService, Generation, Notifier]:
    runs = MeetingAnalysisRunDao(database)
    generation = Generation()
    notifier = Notifier(runs)
    service = MeetingExecutionService(
        runs,
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=indexing,
        indexing_timeout_seconds=timeout,
        lease_seconds=RUN_LEASE,
        report_regions=report_regions,
    )
    return service, generation, notifier


@pytest.fixture
def setup(
    database: TransactionRunner,
) -> tuple[MeetingExecutionService, MeetingAnalysisRunDao, Generation, Notifier]:
    service, generation, notifier = _execution(database, idle_indexing(), timeout=1.0)
    return service, notifier.runs, generation, notifier


async def test_색인이_실패해도_분석_결과를_전달합니다(
    database: TransactionRunner, request_body: Any
) -> None:
    service, _, notifier = _execution(database, Indexing(error=OSError("색인 DB 가 죽었습니다")))
    await service.execute(request_body)
    assert len(notifier.calls) == 1


async def test_색인이_시간을_넘기면_접고_분석_결과를_전달합니다(
    database: TransactionRunner, request_body: Any
) -> None:
    indexing = Indexing(seconds=5.0)
    service, _, notifier = _execution(database, indexing, timeout=0.05)
    await service.execute(request_body)
    assert (len(notifier.calls), indexing.cancelled) == (1, True)


async def test_정상_종료는_색인이_끝난_뒤에_실행을_돌려줍니다(
    database: TransactionRunner, request_body: Any
) -> None:
    indexing = Indexing(seconds=0.2)
    service, _, _ = _execution(database, indexing)
    await service.execute(request_body)
    assert indexing.finished


async def test_전달이_실패하면_색인을_접고_전달_예외를_그대로_올립니다(
    database: TransactionRunner, request_body: Any
) -> None:
    indexing = Indexing(seconds=5.0)
    service, _, notifier = _execution(database, indexing)
    notifier.fail = True
    with pytest.raises(OSError, match="ACK lost"):
        await service.execute(request_body)
    assert indexing.cancelled


async def test_바깥_취소는_색인까지_접고_취소를_올립니다(
    database: TransactionRunner, request_body: Any
) -> None:
    indexing = Indexing(seconds=5.0)
    service, generation, _ = _execution(database, indexing)
    generation.release = anyio.Event()
    running = asyncio.create_task(service.execute(request_body))
    await generation.entered.wait()
    await indexing.started.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert indexing.cancelled


async def test_동시_재접수와_실행은_하나의_생성으로_수렴합니다(
    setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    accepted = await service.accept(request_body)
    assert accepted.status is MeetingRunStatus.ACCEPTED and not generation.calls
    generation.release = anyio.Event()
    completed: list[MeetingAnalysisRunDto] = []

    async def execute() -> None:
        completed.append(await service.execute(request_body))

    async with anyio.create_task_group() as group:
        group.start_soon(execute)
        await generation.entered.wait()
        pending = await service.accept(request_body)
        duplicate = await service.execute(request_body)
        assert pending.status is duplicate.status is MeetingRunStatus.RUNNING
        assert pending.run_id == accepted.run_id
        generation.release.set()
    assert [region for _, region in generation.calls] == [
        AnalysisRegion.RELATIONS,
        AnalysisRegion.EVALUATION,
    ]
    assert all(run_id == accepted.run_id for run_id, _ in generation.calls)
    assert completed[0].status is MeetingRunStatus.TERMINAL and len(notifier.calls) == 1


async def test_부분_저장_후_재진입은_생성없이_중단을_종결합니다(
    setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    generation.crash = True
    with pytest.raises(RuntimeError, match="process stopped"):
        await service.execute(request_body)
    assert not notifier.calls and generation.closed
    recovered = await service.accept(request_body)
    assert recovered.results[0].version == Tsid(902)
    assert recovered.results[1].failure.code == "EXECUTION_INTERRUPTED"
    before = list(generation.calls)
    assert await service.execute(request_body) == recovered
    assert generation.calls == before and len(notifier.calls) == 1


async def test_전달_ACK_유실은_저장된_동일_결과만_재전달합니다(
    setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    notifier.fail = True
    with pytest.raises(OSError, match="ACK lost"):
        await service.execute(request_body)
    before = list(generation.calls)
    notifier.fail = False
    token = str(new_tsid())
    rotated = replace(request_body, callback=replace(request_body.callback, token=token))
    terminal = await service.execute(rotated)
    assert terminal == notifier.calls[0][0] == notifier.calls[1][0]
    assert notifier.calls[1][1].token == token and generation.calls == before


async def test_보관_실패는_다음_생성과_전달을_막습니다(
    database: TransactionRunner, setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    engine = database.engine

    def fail(*args: Any) -> None:
        if args[2].startswith("UPDATE") and "results=" in args[2]:
            raise OSError("save failed")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError, match="save failed"):
            await service.execute(request_body)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert len(generation.calls) == 1 and generation.closed and not notifier.calls
    recovered = await service.accept(request_body)
    assert all(item.failure.code == "EXECUTION_INTERRUPTED" for item in recovered.results)


async def test_누락_영역은_성공_빈_결과가_되지_않습니다(setup: Any, request_body: Any) -> None:
    service, runs, generation, notifier = setup
    generation.short = True
    terminal = await service.execute(request_body)
    assert terminal.results[0].version == Tsid(902)
    assert terminal.results[1].failure.code == "EXECUTION_INTERRUPTED"


@pytest.mark.parametrize("code", ["NOT_READY", "NEW_SOURCE_REQUIRED", "PROGRESS_READ_FAILED"])
async def test_준비_실패는_보관하고_재요청에_관측됩니다(
    database: TransactionRunner, factory: Any, request_body: Any, code: str
) -> None:
    class Readiness:
        async def find_failure(self, inputs: Any) -> RegionFailureDto:
            return RegionFailureDto(code, "준비에 실패했습니다.")

    class Model:
        async def generate_evaluation(self, *args: Any) -> EvaluationDraftsDto:
            pytest.fail("준비 실패 뒤 모델을 호출했습니다")

        async def generate_assignments(self, *args: Any) -> AssignmentDraftsDto:
            pytest.fail("준비 실패 뒤 모델을 호출했습니다")

        async def generate_project_relations(self, *args: Any) -> Any:
            pytest.fail("준비 실패 뒤 모델을 호출했습니다")

    runs = MeetingAnalysisRunDao(database)
    notifier = Notifier(runs)
    service = MeetingExecutionService(
        runs,
        LangGraphMeetingGeneration(
            MeetingGenerationService(
                Readiness(),
                Model(),
                result_version_factory=new_tsid,
                relations=LangGraphRelationsDrafts(
                    Model(), NoRelations(), UnreachableProjects(), 3
                ),
                agendas=AgendaRoute(EmptyAgendas(), False, lambda _run, _summary: None),
            )
        ),
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )
    terminal = await service.execute(request_body)
    assert all(item.failure is not None and item.failure.code == code for item in terminal.results)
    assert await service.accept(request_body) == terminal
    assert await service.execute(request_body) == terminal


async def test_취소는_전파하고_lock_해제_뒤에만_중단을_종결합니다(
    setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    generation.release = anyio.Event()
    completed: list[MeetingAnalysisRunDto] = []

    async def execute() -> None:
        completed.append(await service.execute(request_body))

    async with anyio.create_task_group() as group:
        group.start_soon(execute)
        await generation.entered.wait()
        group.cancel_scope.cancel()
    assert not completed and not notifier.calls and generation.closed
    terminal = await service.accept(request_body)
    assert terminal.status is MeetingRunStatus.TERMINAL
    assert all(item.failure.code == "EXECUTION_INTERRUPTED" for item in terminal.results)


async def test_중단_종결_저장_실패는_접수_응답으로_숨기지_않습니다(
    database: TransactionRunner, setup: Any, request_body: Any
) -> None:
    service, runs, generation, notifier = setup
    generation.crash = True
    with pytest.raises(RuntimeError):
        await service.execute(request_body)
    engine = database.engine

    def fail(*args: Any) -> None:
        if args[2].startswith("UPDATE"):
            raise OSError("interrupt save failed")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError, match="interrupt save failed"):
            await service.accept(request_body)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert not notifier.calls
    terminal = await service.accept(request_body)
    assert terminal.status is MeetingRunStatus.TERMINAL
    assert terminal.results[0].version == Tsid(902)


async def test_단순_재접수가_예약된_생성을_막지_않습니다(
    database: TransactionRunner, request_body: Any
) -> None:
    reached = anyio.Event()
    release = anyio.Event()

    class PausedRead(MeetingAnalysisRunDao):
        pause = True

        async def find_by_id(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
            if self.pause:
                self.pause = False
                reached.set()
                await release.wait()
            return await super().find_by_id(run_id)

    runs = PausedRead(database)
    generation = Generation()
    notifier = Notifier(runs)
    service = MeetingExecutionService(
        runs,
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )

    async def accept() -> None:
        await service.accept(request_body)
        runs.pause = False
        reached.set()

    async with anyio.create_task_group() as group:
        group.start_soon(accept)
        await reached.wait()
        try:
            result = await service.execute(request_body)
        finally:
            release.set()
    assert result.status is MeetingRunStatus.TERMINAL
    assert len(generation.calls) == 2 and len(notifier.calls) == 1


async def test_한_판_기한을_넘기면_끝난_영역을_실어_종결_콜백을_보냅니다(
    database: TransactionRunner, factory: Any, request_body: Any
) -> None:
    class Ready:
        async def find_failure(self, inputs: Any) -> None:
            return None

    class HangingEvaluation:
        async def generate_evaluation(self, *args: Any) -> EvaluationDraftsDto:
            await asyncio.sleep(3600)
            raise AssertionError("기한이 먼저 끊습니다")

        async def generate_assignments(self, *args: Any) -> AssignmentDraftsDto:
            return AssignmentDraftsDto(())

        async def generate_project_relations(self, *args: Any) -> Any:
            raise AssertionError("도착 항목이 없어 부르지 않습니다")

    class HangingAgendas:
        async def summarize_agendas(self, *args: Any) -> AgendaSummaryDto:
            await asyncio.sleep(3600)
            raise AssertionError("기한이 먼저 끊습니다")

    runs = MeetingAnalysisRunDao(database)
    notifier = Notifier(runs)
    service = MeetingExecutionService(
        runs,
        LangGraphMeetingGeneration(
            MeetingGenerationService(
                Ready(),
                HangingEvaluation(),
                result_version_factory=new_tsid,
                relations=LangGraphRelationsDrafts(
                    HangingEvaluation(), NoRelations(), EmptyProjects(), 3
                ),
                agendas=AgendaRoute(HangingAgendas(), False, lambda _run, _summary: None),
                run_timeout_seconds=0.2,
            )
        ),
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )
    async with asyncio.timeout(5):
        terminal = await service.execute(request_body)

    assert [call[0] for call in notifier.calls] == [terminal]
    assert {
        item.region: None if item.failure is None else item.failure.code
        for item in terminal.results
    } == {
        region: None if region is AnalysisRegion.RELATIONS else "GENERATION_TIMEOUT"
        for region in request_body.requested
    }


async def test_종결한_판의_영역_결과는_한_번만_알리고_재전달은_다시_알리지_않습니다(
    database: TransactionRunner, request_body: Any
) -> None:
    reported: list[MeetingAnalysisRunDto] = []
    service, _, _ = _execution(database, idle_indexing(), report_regions=reported.append)
    terminal = await service.execute(request_body)
    await service.execute(request_body)
    await service.accept(request_body)
    assert reported == [terminal]


async def test_생성_스트림이_일찍_끝나_중단으로_닫아도_한_번만_알립니다(
    database: TransactionRunner, request_body: Any
) -> None:
    reported: list[MeetingAnalysisRunDto] = []
    service, generation, _ = _execution(database, idle_indexing(), report_regions=reported.append)
    generation.short = True
    terminal = await service.execute(request_body)
    assert reported == [terminal]


async def test_죽은_판을_재진입이_중단으로_닫을_때_한_번만_알립니다(
    database: TransactionRunner, request_body: Any
) -> None:
    reported: list[MeetingAnalysisRunDto] = []
    service, generation, _ = _execution(database, idle_indexing(), report_regions=reported.append)
    generation.crash = True
    with pytest.raises(RuntimeError, match="process stopped"):
        await service.execute(request_body)
    recovered = await service.accept(request_body)
    await service.execute(request_body)
    assert reported == [recovered]


async def test_알리기가_실패해도_결과는_전달합니다(
    database: TransactionRunner, request_body: Any
) -> None:
    def broken(run: MeetingAnalysisRunDto) -> None:
        raise RuntimeError("meter down")

    service, _, notifier = _execution(database, idle_indexing(), report_regions=broken)
    await service.execute(request_body)
    assert len(notifier.calls) == 1
