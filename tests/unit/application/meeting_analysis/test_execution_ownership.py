"""`MeetingExecution` — 준비 대기와 실행 소유권, 실행 임대."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import anyio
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
from heymoa.application.policies.runtime import RunLeasePolicy
from heymoa.application.services.meeting_execution import MeetingExecution

REGIONS = frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION})
NOW = datetime(2026, 9, 29, 10, tzinfo=UTC)
LEASE = RunLeasePolicy(seconds=60, renew_every_seconds=20)


class MemoryRuns:
    """보관소 대역입니다. 상태 전이는 실제와 같이 `MeetingRun` 이 합니다."""

    def __init__(self) -> None:
        self.rows: dict[Tsid, MeetingRun] = {}
        self.renewed = anyio.Event()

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

    async def start(self, run_id: Tsid, owner: Tsid, lease_expires_at: datetime) -> MeetingRun:
        return self._put(self.rows[run_id].start(owner, lease_expires_at))

    async def renew_lease(
        self, run_id: Tsid, owner: Tsid, lease_expires_at: datetime
    ) -> MeetingRun:
        self.renewed.set()
        return self._put(self.rows[run_id].renew_lease(owner, lease_expires_at))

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

    async def restart(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].restart(expected_owner))

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].release(expected_owner))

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
                await self.runs.start(run_id, self.rival, NOW + timedelta(seconds=LEASE.seconds))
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


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Open(SingleFlight):
    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield True


def _service(
    runs: MemoryRuns,
    generation: Generation,
    clock: Clock | None = None,
    lease: RunLeasePolicy = LEASE,
) -> MeetingExecution:
    return MeetingExecution(
        runs,
        Open(),
        generation,
        Notifier(),
        identifier_factory=new_tsid,
        input_version_factory=lambda inputs: "input-1",
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease=lease,
        clock=clock or Clock(),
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


async def test_준비를_기다리는_동안에는_실행_소유자를_세우지_않습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)

    await _service(runs, generation).execute(request_body)

    assert generation.seen == [(MeetingRunStatus.ACCEPTED, None)]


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
    return await runs.start(run.run_id, owner, NOW + timedelta(seconds=LEASE.seconds))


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

    assert generation.leases == [NOW + timedelta(seconds=LEASE.seconds)]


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
    clock = Clock(NOW + timedelta(seconds=LEASE.seconds))

    delivered = await _service(runs, generation, clock).execute_queued(request_body, NOW)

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


async def test_생성이_길어지면_도는_동안_임대를_연장합니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    clock = Clock()

    class Slow(Generation):
        """임대가 한 번 늘 때까지 첫 영역을 붙잡습니다."""

        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            clock.now = NOW + timedelta(seconds=30)
            with anyio.fail_after(2):
                await self.runs.renewed.wait()
            assert self.runs.rows[job.run_id].lease_expires_at == clock.now + timedelta(
                seconds=LEASE.seconds
            )
            async for item in super().generate_regions(job, failure):
                yield item

    lease = RunLeasePolicy(seconds=60, renew_every_seconds=0.01)
    run = await _service(runs, Slow(runs), clock, lease).execute(request_body)

    assert run.status is MeetingRunStatus.TERMINAL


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


async def test_소유권을_잃으면_임대를_늘리지_못해_실행을_멈춥니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()

    class Hijacked(Generation):
        """도는 사이 다른 태스크가 임대 만료를 보고 넘겨받습니다."""

        async def generate_regions(
            self, job: MeetingAnalysisJob, failure: RegionFailure | None
        ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
            run = self.runs.rows[job.run_id]
            assert run.owner is not None
            await self.runs.restart(job.run_id, run.owner)
            await anyio.sleep(2)
            yield AnalysisRegion.RELATIONS, RegionFailure("FAILED", "실패했습니다.")

    lease = RunLeasePolicy(seconds=60, renew_every_seconds=0.01)
    with anyio.fail_after(1):
        delivered = await _service(runs, Hijacked(runs), lease=lease).execute_queued(
            request_body, NOW
        )

    assert delivered is False, "넘겨받은 태스크가 끝내므로 이 수신은 못 잡은 것입니다"


async def test_실행_시작_줄에_소유자와_준비_대기_시간을_남깁니다(
    request_body: MeetingAnalysisRequest, caplog: pytest.LogCaptureFixture
) -> None:
    runs = MemoryRuns()
    clock = Clock()

    class Waiting(Generation):
        async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
            clock.now = NOW + timedelta(seconds=2)
            return None

    with caplog.at_level(logging.INFO):
        await _service(runs, Waiting(runs), clock).execute_queued(request_body, NOW)

    [started] = [r.getMessage() for r in caplog.records if "실행 시작" in r.getMessage()]
    [run] = runs.rows.values()
    assert f"owner={run.owner}" in started and "ready_ms=2000" in started
