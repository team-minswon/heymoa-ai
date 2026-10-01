from dataclasses import replace

import anyio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingRunStatus
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.infrastructure.container.analysis_lanes import build_analysis_running
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version as meeting_input_version
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import idle_indexing
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_execution as meeting_execution

meeting = meeting_execution.meeting
ONE_ANALYSIS = load_policies().database.model_copy(update={"analysis_share": 2})
"""회의 자리 하나, 프로젝트 자리 하나입니다. 둘째 회의 분석이 자리 없이 재접수를 기다리는지 봅니다."""


async def test_포화된_회의_분석은_연결을_점유하지_않고_같은_접수로_재개합니다(
    schema: str, meeting: MeetingInput
) -> None:
    engine = create_async_engine(schema, pool_size=2, max_overflow=0, pool_timeout=0.2)
    slots = build_analysis_running(ONE_ANALYSIS)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    runs = PgMeetingRuns(sessions)
    generation = meeting_execution.Generation()
    generation.release = anyio.Event()
    notifier = meeting_execution.Notifier(runs)
    service = MeetingExecution(
        runs,
        slots.meeting,
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=meeting_input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )
    callback = CallbackTarget("https://server.test/callback", None)
    regions = frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION})
    first = MeetingAnalysisRequest(
        new_tsid(), meeting, regions, callback, KnowledgeReader(new_tsid(), new_tsid())
    )
    second = replace(first, request_id=new_tsid())
    try:
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(service.execute, first)
                await generation.entered.wait()
                try:
                    pending = await service.execute(second)
                    assert (pending.status, len(generation.calls)) == (
                        MeetingRunStatus.ACCEPTED,
                        1,
                    )
                finally:
                    generation.release.set()
            generation.release = None
            completed = await service.execute(second)
        assert completed.status is MeetingRunStatus.TERMINAL
    finally:
        await engine.dispose()


async def test_회의_자리가_다_차도_프로젝트_풀의_자리는_비어_있습니다() -> None:
    slots = build_analysis_running(ONE_ANALYSIS)
    seated: dict[str, bool] = {}

    async def claim(pool: LimitedSingleFlight, name: str) -> None:
        async with pool.claim(name) as acquired:
            seated[name] = acquired

    async with slots.meeting.claim("meeting") as acquired:
        assert acquired
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(claim, slots.meeting, "meeting-2")
            tasks.start_soon(claim, slots.project, "project")

    assert seated == {"meeting-2": False, "project": True}
