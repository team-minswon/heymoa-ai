"""`MeetingExecution` — 준비 대기와 실행 소유권, 실행 임대.

임대는 시작 때 한 번 적고 늘리지 않습니다. 보관소 대역의 `clock` 이 DB 의 `now()` 자리입니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from tests.doubles.ports import idle_indexing

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob, MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegion,
    MeetingRun,
    MeetingRunStatus,
)
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_execution import MeetingExecution

REGIONS = frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION})
NOW = datetime(2026, 9, 29, 10, tzinfo=UTC)
LEASE_SECONDS = 360.0


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class MemoryRuns:
    """보관소 대역입니다. 상태 전이는 실제와 같이 `MeetingRun` 이 합니다."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.rows: dict[Tsid, MeetingRun] = {}
        self.clock = clock or Clock()

    async def accept(self, job: MeetingAnalysisJob) -> MeetingRun:
        for run in self.rows.values():
            if run.request_id == job.request_id:
                return run
        run = MeetingRun(
            job.request_id,
            job.run_id,
            job.input_version,
            job.requested,
            job.callback.url,
            b"snapshot",
            MeetingRunStatus.ACCEPTED,
            None,
            (),
            job.inputs.note_id,
            job.inputs.project_id,
        )
        self.rows[run.run_id] = run
        return run

    async def load(self, run_id: Tsid) -> MeetingRun | None:
        return self.rows.get(run_id)

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> MeetingRun:
        expires_at = self.clock() + timedelta(seconds=lease_seconds)
        return self._put(self.rows[run_id].start(owner, expires_at))

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingRun:
        archived = (
            ArchivedRegion(region, None, None, result)
            if isinstance(result, RegionFailure)
            else ArchivedRegion(region, result.version, b"{}", None)
        )
        return self._put(self.rows[run_id].record_region(owner, archived))

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].interrupt(expected_owner))

    async def restart_stale(self, run_id: Tsid) -> MeetingRun | None:
        return self._put_taken(self.rows[run_id].restart_stale(self.clock()))

    async def interrupt_stale(self, run_id: Tsid) -> MeetingRun | None:
        return self._put_taken(self.rows[run_id].interrupt_stale(self.clock()))

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].drop_lease(owner, self.clock()))

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].release(expected_owner))

    def _put_taken(self, run: MeetingRun | None) -> MeetingRun | None:
        return None if run is None else self._put(run)

    def _put(self, run: MeetingRun) -> MeetingRun:
        self.rows[run.run_id] = run
        return run


class Generation:
    """준비를 볼 때 보관된 실행의 상태와 소유자를 적습니다."""

    def __init__(self, runs: MemoryRuns) -> None:
        self.runs = runs
        self.seen: list[tuple[MeetingRunStatus, Tsid | None]] = []
        self.generated: list[Tsid] = []
        self.rival: Tsid | None = None
        """있으면 준비를 기다리는 사이 다른 태스크가 이 소유자로 먼저 시작합니다."""

    async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
        self.seen.extend((run.status, run.owner) for run in self.runs.rows.values())
        if self.rival is not None:
            for run_id in list(self.runs.rows):
                await self.runs.start(run_id, self.rival, LEASE_SECONDS)
        return None

    async def generate_regions(
        self, job: MeetingAnalysisJob, failure: RegionFailure | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
        self.generated.append(job.run_id)
        for region in sorted(job.requested):
            yield region, RegionFailure("FAILED", "실패했습니다.")


class Notifier:
    def __init__(self) -> None:
        self.runs: list[MeetingRun] = []

    async def notify(self, run: MeetingRun, target: CallbackTarget) -> None:
        self.runs.append(run)


class Open(SingleFlight):
    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield True


def _service(runs: MemoryRuns, generation: Generation) -> MeetingExecution:
    return MeetingExecution(
        runs,
        Open(),
        generation,
        Notifier(),
        identifier_factory=new_tsid,
        input_version_factory=lambda inputs: "input-1",
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=LEASE_SECONDS,
        clock=runs.clock,
    )


@pytest.fixture
def request_body(meeting: MeetingInput) -> MeetingAnalysisRequest:
    return MeetingAnalysisRequest(
        new_tsid(),
        meeting,
        REGIONS,
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReader(Tsid(1), Tsid(2)),
    )


async def _running(runs: MemoryRuns, request: MeetingAnalysisRequest, owner: Tsid) -> MeetingRun:
    """다른 태스크가 이 요청을 시작해 둔 모양입니다."""
    run = await runs.accept(
        MeetingAnalysisJob(
            request.request_id,
            new_tsid(),
            request.inputs,
            "input-1",
            request.requested,
            request.callback,
            request.reader,
        )
    )
    return await runs.start(run.run_id, owner, LEASE_SECONDS)


async def test_준비를_기다리는_동안에는_실행_소유자를_세우지_않습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)

    await _service(runs, generation).execute(request_body)

    assert generation.seen == [(MeetingRunStatus.ACCEPTED, None)]


async def test_소유자는_세운_시각부터_임대_길이만큼_실행을_가집니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()

    class Probe(Generation):
        leases: list[datetime | None]

        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            self.leases = [run.lease_expires_at for run in self.runs.rows.values()]
            async for item in super().generate_regions(job, failure):
                yield item

    generation = Probe(runs)
    await _service(runs, generation).execute(request_body)

    assert generation.leases == [NOW + timedelta(seconds=LEASE_SECONDS)]


async def test_임대가_남은_실행은_건드리지_않고_메시지를_남깁니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)
    running = await _running(runs, request_body, Tsid(77))

    delivered = await _service(runs, generation).execute_queued(request_body, NOW)

    assert (delivered, generation.generated, runs.rows[running.run_id]) == (False, [], running)


async def test_임대가_지난_실행은_다른_태스크가_처음부터_이어_받습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)
    running = await _running(runs, request_body, Tsid(77))
    runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)

    delivered = await _service(runs, generation).execute_queued(request_body, NOW)

    run = runs.rows[running.run_id]
    assert (delivered, generation.generated, run.status, run.restarted) == (
        True,
        [running.run_id],
        MeetingRunStatus.TERMINAL,
        True,
    )


async def test_준비를_기다리는_사이_다른_태스크가_시작했으면_오류_없이_메시지를_남깁니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)
    generation.rival = Tsid(77)

    delivered = await _service(runs, generation).execute_queued(request_body, NOW)

    assert (delivered, generation.generated) == (False, [])


async def test_취소가_아닌_예외로_끝나면_그_자리에서_임대를_놓습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()

    class Broken(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            raise RuntimeError("모델 경로가 깨졌습니다")
            yield  # pragma: no cover

    with pytest.raises(RuntimeError):
        await _service(runs, Broken(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.status, run.is_leased(NOW)) == (MeetingRunStatus.RUNNING, False)


async def test_종료로_끊긴_실행은_접수로_되돌리기만_하고_임대를_따로_놓지_않습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    """되돌리기가 임대도 지웁니다. 종료 중 쓰기를 한 번으로 줄입니다."""

    class Counting(MemoryRuns):
        drops = 0

        async def drop_lease(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
            self.drops += 1
            return await super().drop_lease(run_id, owner)

    runs = Counting()

    class Stopped(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            raise asyncio.CancelledError
            yield  # pragma: no cover

    with pytest.raises(asyncio.CancelledError):
        await _service(runs, Stopped(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.status, runs.drops) == (MeetingRunStatus.ACCEPTED, 0)


async def test_임대를_못_놓아도_원래_예외를_올리고_WARNING_을_남깁니다(
    request_body: MeetingAnalysisRequest, caplog: pytest.LogCaptureFixture
) -> None:
    """정리 실패가 원래 실패를 가리면 큐 로그에 DB 오류만 남아 어디서 깨졌는지 모릅니다."""

    class StuckDrop(MemoryRuns):
        async def drop_lease(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
            raise OSError("db down")

    runs = StuckDrop()

    class Broken(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            raise RuntimeError("모델 경로가 깨졌습니다")
            yield  # pragma: no cover

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError):
        await _service(runs, Broken(runs)).execute_queued(request_body, NOW)

    assert "임대를 못 놓았습니다" in caplog.text and "where=" in caplog.text


async def test_넘겨받힌_뒤의_늦은_쓰기는_소유자_비교에_막혀_못_잡은_것으로_끝납니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()

    class Overdue(Generation):
        """한 판이 임대를 넘기는 사이 다른 태스크가 넘겨받습니다."""

        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            self.runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)
            await self.runs.restart_stale(job.run_id)
            yield AnalysisRegion.RELATIONS, RegionFailure("FAILED", "실패했습니다.")

    delivered = await _service(runs, Overdue(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (delivered, run.status, run.results) == (False, MeetingRunStatus.ACCEPTED, ())


async def test_실행_시작_줄에_소유자와_준비_대기_시간을_남깁니다(
    request_body: MeetingAnalysisRequest, caplog: pytest.LogCaptureFixture
) -> None:
    runs = MemoryRuns()

    class Waiting(Generation):
        async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
            runs.clock.now = NOW + timedelta(seconds=2)
            return None

    with caplog.at_level(logging.INFO):
        await _service(runs, Waiting(runs)).execute_queued(request_body, NOW)

    [started] = [r.getMessage() for r in caplog.records if "실행 시작" in r.getMessage()]
    [run] = runs.rows.values()
    assert f"owner={run.owner}" in started and "ready_ms=2000" in started
