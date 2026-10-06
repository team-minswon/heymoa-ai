"""`MeetingExecutionService` — 준비 대기와 실행 소유권, 실행 담당.

담당은 시작 때 한 번 적고 늘리지 않습니다. 보관소 대역의 `clock` 이 DB 의 `now()` 자리입니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from tests.doubles.ports import idle_indexing
from tests.doubles.run_claims import claim, drops, reclaim_expired

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import (
    MeetingAnalysisJobDto,
    MeetingAnalysisRequestDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
    ReleaseOutcome,
)
from heymoa.application.services.run_claims import RenewalOutcome, ReportRenewal, RunEvent

REGIONS = frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION})
NOW = datetime(2026, 9, 29, 10, tzinfo=UTC)
LEASE_SECONDS = 360.0


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class MemoryRuns:
    """보관소 대역입니다. 상태 전이는 실제와 같이 `MeetingAnalysisRunDto` 이 합니다."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.rows: dict[Tsid, MeetingAnalysisRunDto] = {}
        self.clock = clock or Clock()

    async def get_or_create(self, job: MeetingAnalysisJobDto) -> MeetingAnalysisRunDto:
        for run in self.rows.values():
            if run.request_id == job.request_id:
                return run
        run = MeetingAnalysisRunDto(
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

    async def find_by_id(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        return self.rows.get(run_id)

    async def find_by_request_id(self, request_id: Tsid) -> MeetingAnalysisRunDto | None:
        return next((run for run in self.rows.values() if run.request_id == request_id), None)

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
    ) -> MeetingAnalysisRunDto:
        return self._put(change(self.rows[run_id], self.clock()))

    async def try_update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto | None],
    ) -> MeetingAnalysisRunDto | None:
        return self._put_taken(change(self.rows[run_id], self.clock()))

    async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
        until = self.clock() + timedelta(seconds=seconds)
        self._put(self.rows[run_id].renew_claim(owner, until))

    async def update_region(
        self,
        run_id: Tsid,
        claimed_by: Tsid,
        region: AnalysisRegion,
        result: RegionSuccessDto[RegionResult] | RegionFailureDto,
    ) -> MeetingAnalysisRunDto:
        archived = (
            ArchivedRegionDto(region, None, None, result)
            if isinstance(result, RegionFailureDto)
            else ArchivedRegionDto(region, result.version, b"{}", None)
        )
        return self._put(self.rows[run_id].record_region(claimed_by, archived))

    def _put_taken(self, run: MeetingAnalysisRunDto | None) -> MeetingAnalysisRunDto | None:
        return None if run is None else self._put(run)

    def _put(self, run: MeetingAnalysisRunDto) -> MeetingAnalysisRunDto:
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

    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
        self.seen.extend((run.status, run.claimed_by) for run in self.runs.rows.values())
        if self.rival is not None:
            for run_id in list(self.runs.rows):
                await self.runs.update(run_id, claim(self.rival, LEASE_SECONDS))
        return None

    async def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]]:
        self.generated.append(job.run_id)
        for region in sorted(job.requested):
            yield region, RegionFailureDto("FAILED", "실패했습니다.")


class Notifier:
    def __init__(self, error: Exception | None = None) -> None:
        self.runs: list[MeetingAnalysisRunDto] = []
        self.targets: list[CallbackTarget] = []
        self.error = error

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        self.runs.append(run)
        self.targets.append(target)
        if self.error is not None:
            raise self.error

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        """진행 콜백은 이 대역의 관심이 아닙니다. 따로 보는 검사는 `Progressing` 을 씁니다."""


def _service(
    runs: MemoryRuns,
    generation: Generation,
    report_release: Callable[[ReleaseOutcome], None] | None = None,
    notifier: Notifier | None = None,
    report_event: Callable[[RunEvent], None] | None = None,
    lease_renewal: LeaseRenewalPolicy | None = None,
    report_renewal: ReportRenewal | None = None,
) -> MeetingExecutionService:
    return MeetingExecutionService(
        runs,
        generation,
        notifier or Notifier(),
        identifier_factory=new_tsid,
        input_version_factory=lambda inputs: "input-1",
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=LEASE_SECONDS,
        lease_renewal=lease_renewal,
        report_release=report_release,
        report_event=report_event,
        report_renewal=report_renewal,
        clock=runs.clock,
    )


@pytest.fixture
def request_body(meeting: MeetingInputDto) -> MeetingAnalysisRequestDto:
    return MeetingAnalysisRequestDto(
        new_tsid(),
        meeting,
        REGIONS,
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


async def _running(
    runs: MemoryRuns, request: MeetingAnalysisRequestDto, owner: Tsid
) -> MeetingAnalysisRunDto:
    """다른 태스크가 이 요청을 시작해 둔 모양입니다."""
    run = await runs.get_or_create(
        MeetingAnalysisJobDto(
            request.request_id,
            new_tsid(),
            request.inputs,
            "input-1",
            request.requested,
            request.callback,
            request.reader,
        )
    )
    return await runs.update(run.run_id, claim(owner, LEASE_SECONDS))


def _target(url: str) -> CallbackTarget | None:
    return CallbackTarget(url, "token")


async def test_server_에_본문이_없어도_종결_결과는_보관된_주소로_다시_보냅니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    notifier = Notifier()
    service = _service(runs, Generation(runs), notifier=notifier)
    await service.execute_queued(request_body, NOW)

    assert await service.resend_archived(request_body.request_id, _target) is True

    [run] = runs.rows.values()
    assert notifier.runs == [run, run]
    assert notifier.targets[-1] == CallbackTarget(request_body.callback.url, "token")


async def test_종결하지_않은_실행은_server_에_본문이_없으면_보내지_않고_지웁니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    notifier = Notifier()
    service = _service(runs, Generation(runs), notifier=notifier)
    await _running(runs, request_body, new_tsid())

    assert await service.resend_archived(request_body.request_id, _target) is True
    assert await service.resend_archived(new_tsid(), _target) is True

    assert notifier.runs == []


async def test_보관_결과_재전송이_실패하면_올려_메시지를_남깁니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    service = _service(runs, Generation(runs), notifier=Notifier(OSError("callback 5xx")))
    with pytest.raises(OSError):
        await service.execute_queued(request_body, NOW)

    with pytest.raises(OSError, match="callback 5xx"):
        await service.resend_archived(request_body.request_id, _target)


async def test_준비를_기다리는_동안에는_실행_소유자를_세우지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)

    await _service(runs, generation).execute(request_body)

    assert generation.seen == [(MeetingRunStatus.ACCEPTED, None)]


async def test_소유자는_세운_시각부터_담당_길이만큼_실행을_가집니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()

    class Probe(Generation):
        leases: list[datetime | None]

        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            self.leases = [run.claimed_until for run in self.runs.rows.values()]
            async for item in super().generate_regions(job, failure):
                yield item

    generation = Probe(runs)
    await _service(runs, generation).execute(request_body)

    assert generation.leases == [NOW + timedelta(seconds=LEASE_SECONDS)]


async def test_담당이_남은_실행은_건드리지_않고_메시지를_남깁니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)
    running = await _running(runs, request_body, Tsid(77))

    delivered = await _service(runs, generation).execute_queued(request_body, NOW)

    assert (delivered, generation.generated, runs.rows[running.run_id]) == (False, [], running)


async def test_담당이_지난_실행은_다른_태스크가_처음부터_이어_받습니다(
    request_body: MeetingAnalysisRequestDto,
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
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)
    generation.rival = Tsid(77)

    delivered = await _service(runs, generation).execute_queued(request_body, NOW)

    assert (delivered, generation.generated) == (False, [])


async def test_취소가_아닌_예외로_끝나면_그_자리에서_담당을_놓습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()

    class Broken(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            raise RuntimeError("모델 경로가 깨졌습니다")
            yield  # pragma: no cover

    with pytest.raises(RuntimeError):
        await _service(runs, Broken(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.status, run.is_claimed(NOW)) == (MeetingRunStatus.RUNNING, False)


async def test_종료로_끊긴_실행은_접수로_되돌리기만_하고_담당을_따로_놓지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """되돌리기가 담당도 지웁니다. 종료 중 쓰기를 한 번으로 줄입니다."""

    class Counting(MemoryRuns):
        drops = 0

        async def update(
            self,
            run_id: Tsid,
            change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
        ) -> MeetingAnalysisRunDto:
            if drops(self.rows[run_id], change):
                self.drops += 1
            return await super().update(run_id, change)

    runs = Counting()

    class Stopped(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            raise asyncio.CancelledError
            yield  # pragma: no cover

    with pytest.raises(asyncio.CancelledError):
        await _service(runs, Stopped(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.status, runs.drops) == (MeetingRunStatus.ACCEPTED, 0)


async def test_인수된_뒤_종료되면_현재_소유자의_실행을_두고_INFO_와_카운터만_남깁니다(
    request_body: MeetingAnalysisRequestDto, caplog: pytest.LogCaptureFixture
) -> None:
    """옛 일꾼의 정리가 저장된 owner 로 되돌리면 인수한 일꾼의 영역 결과가 지워집니다."""
    runs = MemoryRuns()
    rival = new_tsid()
    outcomes: list[ReleaseOutcome] = []

    class TakenOver(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            self.runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)
            await self.runs.try_update(job.run_id, reclaim_expired)
            await self.runs.update(job.run_id, claim(rival, LEASE_SECONDS))
            await self.runs.update_region(
                job.run_id, rival, AnalysisRegion.RELATIONS, RegionFailureDto("FAILED", "실패")
            )
            raise asyncio.CancelledError
            yield  # pragma: no cover

    service = _service(runs, TakenOver(runs), outcomes.append)

    with caplog.at_level(logging.INFO), pytest.raises(asyncio.CancelledError):
        await service.execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.status, run.claimed_by, len(run.results), outcomes) == (
        MeetingRunStatus.RUNNING,
        rival,
        1,
        ["conflict"],
    )
    assert "다른 소유자" in caplog.text and "WARNING" not in caplog.text


async def test_담당을_못_놓아도_원래_예외를_올리고_WARNING_을_남깁니다(
    request_body: MeetingAnalysisRequestDto, caplog: pytest.LogCaptureFixture
) -> None:
    """정리 실패가 원래 실패를 가리면 큐 로그에 DB 오류만 남아 어디서 깨졌는지 모릅니다."""

    class StuckDrop(MemoryRuns):
        async def update(
            self,
            run_id: Tsid,
            change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
        ) -> MeetingAnalysisRunDto:
            if drops(self.rows[run_id], change):
                raise OSError("db down")
            return await super().update(run_id, change)

    runs = StuckDrop()

    class Broken(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            raise RuntimeError("모델 경로가 깨졌습니다")
            yield  # pragma: no cover

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError):
        await _service(runs, Broken(runs)).execute_queued(request_body, NOW)

    assert "담당을 못 놓았습니다" in caplog.text and "where=" in caplog.text


async def test_넘겨받힌_뒤의_늦은_쓰기는_소유자_비교에_막혀_못_잡은_것으로_끝납니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()

    class Overdue(Generation):
        """한 판이 담당을 넘기는 사이 다른 태스크가 넘겨받습니다."""

        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            self.runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)
            await self.runs.try_update(job.run_id, reclaim_expired)
            yield AnalysisRegion.RELATIONS, RegionFailureDto("FAILED", "실패했습니다.")

    delivered = await _service(runs, Overdue(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (delivered, run.status, run.results) == (False, MeetingRunStatus.ACCEPTED, ())


async def test_담당이_남은_실행은_busy_사건으로_셉니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    events: list[RunEvent] = []
    await _running(runs, request_body, Tsid(77))

    await _service(runs, Generation(runs), report_event=events.append).execute_queued(
        request_body, NOW
    )

    assert events == ["busy"]


async def test_담당이_지난_실행의_재시작_인수를_사건으로_셉니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    events: list[RunEvent] = []
    await _running(runs, request_body, Tsid(77))
    runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)

    await _service(runs, Generation(runs), report_event=events.append).execute_queued(
        request_body, NOW
    )

    assert events == ["takeover_restart"]


async def test_두_번째로_끊긴_실행의_중단_인수를_사건으로_셉니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    events: list[RunEvent] = []
    running = await _running(runs, request_body, Tsid(77))
    runs.rows[running.run_id] = replace(running, restarted=True)
    runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)

    await _service(runs, Generation(runs), report_event=events.append).execute_queued(
        request_body, NOW
    )

    assert events == ["takeover_interrupt"]


async def test_종결_결과의_재배달과_본문_없음_재전송을_사건으로_셉니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    events: list[RunEvent] = []
    service = _service(runs, Generation(runs), report_event=events.append)
    await service.execute_queued(request_body, NOW)

    await service.execute_queued(request_body, NOW)
    await service.resend_archived(request_body.request_id, _target)

    assert events == ["callback_resent", "callback_resent"]


async def test_사건_관측이_예외를_던져도_실행_판정은_그대로입니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """지표 쪽 장애가 큐 메시지 처리를 실패로 바꾸면 메시지가 재배달되다 DLQ 로 갑니다."""
    runs = MemoryRuns()
    await _running(runs, request_body, Tsid(77))

    def broken(event: RunEvent) -> None:
        raise RuntimeError("meter down")

    delivered = await _service(runs, Generation(runs), report_event=broken).execute_queued(
        request_body, NOW
    )

    assert delivered is False


async def test_잠그기_전에_다른_태스크가_종결했으면_중단_인수가_아니라_재전송으로_셉니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """`take_expired` 는 종결된 행을 그대로 돌려줍니다. 그것을 인수로 세면 없는 중단이 지표에 남습니다."""
    runs = MemoryRuns()
    events: list[RunEvent] = []
    running = await _running(runs, request_body, Tsid(77))
    runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)

    class Finishing(MemoryRuns):
        """잠그는 순간에는 기존 소유자가 이미 종결해 둔 행입니다."""

        async def try_update(
            self,
            run_id: Tsid,
            change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto | None],
        ) -> MeetingAnalysisRunDto | None:
            for region in sorted(self.rows[run_id].requested):
                await self.update_region(run_id, Tsid(77), region, RegionFailureDto("FAILED", "x"))
            return await super().try_update(run_id, change)

    finishing = Finishing(runs.clock)
    finishing.rows = runs.rows
    delivered = await _service(
        finishing, Generation(finishing), report_event=events.append
    ).execute_queued(request_body, NOW)

    assert (delivered, events, finishing.rows[running.run_id].restarted) == (
        True,
        ["callback_resent"],
        False,
    )


# --- 임대 갱신 (APP-873) ------------------------------------------------------------------

RENEWAL = LeaseRenewalPolicy(ttl_seconds=0.4, every_seconds=0.05)
"""실제 시계로 돕니다. 마지막 성공 뒤 0.35초를 못 늘리면 확인 불가입니다."""


class Blocking(Generation):
    """생성이 끝나지 않습니다. 갱신 루프의 취소만이 멈출 수 있습니다."""

    def __init__(self, runs: MemoryRuns) -> None:
        super().__init__(runs)
        self.cancelled = False

    async def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]]:
        self.generated.append(job.run_id)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        yield AnalysisRegion.RELATIONS, RegionFailureDto("FAILED", "x")  # pragma: no cover


def _outcomes() -> tuple[list[RenewalOutcome], ReportRenewal]:
    seen: list[RenewalOutcome] = []
    return seen, lambda outcome, _interval: seen.append(outcome)


class Renewals(MemoryRuns):
    """담당 기한을 늘린 쓰기만 셉니다."""

    renewals = 0

    async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
        if self.rows[run_id].status is MeetingRunStatus.RUNNING:
            self.renewals += 1
        await super().renew_claim(run_id, owner, seconds)


async def test_갱신_중_다른_태스크가_넘겨받으면_생성을_취소하고_거짓입니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """임대를 잃은 뒤에도 LLM 을 계속 태우면 낭비이고, 결과 쓰기는 어차피 소유자 비교에 막힙니다."""
    runs = MemoryRuns()
    generation = Blocking(runs)
    outcomes, report = _outcomes()
    service = _service(runs, generation, lease_renewal=RENEWAL, report_renewal=report)

    async def rival() -> None:
        await asyncio.sleep(0.12)
        [run] = runs.rows.values()
        runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)
        await runs.try_update(run.run_id, reclaim_expired)

    delivered, _ = await asyncio.gather(service.execute_queued(request_body, NOW), rival())

    assert (delivered, generation.cancelled, outcomes[-1]) == (False, True, "lost")


async def test_갱신_쓰기가_연속_실패해_허용을_넘기면_생성을_취소합니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """DB 만 끊긴 좀비가 임대를 확인 못 한 채 한 판 기한까지 LLM 을 태우지 않게 합니다."""

    class RenewFailing(MemoryRuns):
        async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
            raise OSError("db down")

    runs = RenewFailing()
    generation = Blocking(runs)
    outcomes, report = _outcomes()

    delivered = await _service(
        runs, generation, lease_renewal=RENEWAL, report_renewal=report
    ).execute_queued(request_body, NOW)

    assert (delivered, generation.cancelled, outcomes[-1], set(outcomes[:-1])) == (
        False,
        True,
        "unconfirmed",
        {"failed"},
    )


async def test_갱신_쓰기가_한_번_실패해도_생성은_계속됩니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    class FlakyOnce(MemoryRuns):
        failed = False

        async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
            if not self.failed:
                self.failed = True
                raise OSError("db hiccup")
            await super().renew_claim(run_id, owner, seconds)

    class Slow(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            await asyncio.sleep(0.15)
            async for item in super().generate_regions(job, failure):
                yield item

    runs = FlakyOnce()
    outcomes, report = _outcomes()

    delivered = await _service(
        runs, Slow(runs), lease_renewal=RENEWAL, report_renewal=report
    ).execute_queued(request_body, NOW)

    assert delivered and outcomes[:2] == ["failed", "renewed"]


async def test_갱신이_켜지면_claim_이_갱신_TTL_로_적히고_종결_뒤에는_더_늘리지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = Renewals()
    claimed: list[datetime | None] = []

    class Peeking(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            claimed.append(self.runs.rows[job.run_id].claimed_until)
            await asyncio.sleep(0.12)
            async for item in super().generate_regions(job, failure):
                yield item

    await _service(runs, Peeking(runs), lease_renewal=RENEWAL).execute_queued(request_body, NOW)
    after = runs.renewals
    await asyncio.sleep(0.12)

    assert (claimed, after >= 1, runs.renewals) == (
        [NOW + timedelta(seconds=RENEWAL.ttl_seconds)],
        True,
        after,
    )


async def test_갱신을_끄면_claim_이_lease_seconds_로_적히고_갱신_쓰기가_없습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = Renewals()

    await _service(runs, Generation(runs)).execute_queued(request_body, NOW)

    [run] = runs.rows.values()
    assert (run.claimed_until, runs.renewals) == (NOW + timedelta(seconds=LEASE_SECONDS), 0)


async def test_생성이_예외로_끝나면_갱신_루프도_같이_끝납니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """루프가 남으면 놓은 담당을 다시 늘려, 다음 수신이 끊긴 실행을 TTL 만큼 늦게 넘겨받습니다."""
    runs = Renewals()

    class BrokenLater(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            await asyncio.sleep(0.12)
            raise RuntimeError("모델 경로가 깨졌습니다")
            yield  # pragma: no cover

    with pytest.raises(RuntimeError):
        await _service(runs, BrokenLater(runs), lease_renewal=RENEWAL).execute_queued(
            request_body, NOW
        )
    after = runs.renewals
    await asyncio.sleep(0.12)

    assert (after >= 1, runs.renewals) == (True, after)


async def test_종료로_취소되면_갱신_루프가_취소를_삼키지_않고_접수로_되돌립니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    """갱신 태스크가 잠든 사이 온 취소입니다. 묶음으로 올라오면 취소 분기를 못 타 되돌리기가 빠집니다."""
    runs = MemoryRuns()
    generation = Blocking(runs)
    released: list[ReleaseOutcome] = []
    service = _service(runs, generation, report_release=released.append, lease_renewal=RENEWAL)
    running = asyncio.create_task(service.execute_queued(request_body, NOW))
    await asyncio.sleep(0.12)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    [run] = runs.rows.values()
    assert (generation.cancelled, run.status, released) == (
        True,
        MeetingRunStatus.ACCEPTED,
        ["released"],
    )


class Progressing(Notifier):
    """진행 콜백마다 그때 정해진 영역을 적습니다."""

    def __init__(self, error: Exception | None = None) -> None:
        super().__init__()
        self.progress: list[list[AnalysisRegion]] = []
        self.progress_error = error

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        self.progress.append([item.region for item in run.results])
        if self.progress_error is not None:
            raise self.progress_error


async def test_영역이_정해질_때마다_종결_전이면_정해진_영역을_진행_콜백으로_보냅니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    notifier = Progressing()

    await _service(runs, Generation(runs), notifier=notifier).execute_queued(request_body, NOW)

    assert (notifier.progress, len(notifier.runs)) == ([[AnalysisRegion.EVALUATION]], 1)


async def test_퇴역_영역만_정해졌으면_진행_콜백을_보내지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    class Retiring(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            yield AnalysisRegion.EVALUATION, EVALUATION_RETIRED
            yield AnalysisRegion.RELATIONS, RegionFailureDto("FAILED", "실패했습니다.")

    runs = MemoryRuns()
    notifier = Progressing()

    await _service(runs, Retiring(runs), notifier=notifier).execute_queued(request_body, NOW)

    assert (notifier.progress, len(notifier.runs)) == ([], 1)


async def test_준비_실패로_닫은_영역은_진행_콜백으로_보내지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    class NotReady(Generation):
        async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
            return RegionFailureDto("NOT_READY", "준비되지 않았습니다.")

    runs = MemoryRuns()
    notifier = Progressing()

    await _service(runs, NotReady(runs), notifier=notifier).execute_queued(request_body, NOW)

    assert (notifier.progress, len(notifier.runs)) == ([], 1)


async def test_진행_콜백이_실패해도_다시_보내지_않고_종결_콜백은_보냅니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    runs = MemoryRuns()
    notifier = Progressing(OSError("server down"))

    delivered = await _service(runs, Generation(runs), notifier=notifier).execute_queued(
        request_body, NOW
    )

    assert (delivered, len(notifier.progress), len(notifier.runs)) == (True, 1, 1)


async def test_끊긴_실행을_이어받으면_정해진_영역은_다시_만들지_않습니다(
    request_body: MeetingAnalysisRequestDto,
) -> None:
    class Remembering(Generation):
        async def generate_regions(
            self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
        ) -> AsyncGenerator[
            tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]
        ]:
            self.requested = job.requested
            async for item in super().generate_regions(job, failure):
                yield item

    runs = MemoryRuns()
    generation = Remembering(runs)
    running = await _running(runs, request_body, Tsid(77))
    settled = ArchivedRegionDto(
        AnalysisRegion.RELATIONS, None, None, RegionFailureDto("FAILED", "실패했습니다.")
    )
    runs.rows[running.run_id] = running.record_region(Tsid(77), settled)
    runs.clock.now = NOW + timedelta(seconds=LEASE_SECONDS)

    await _service(runs, generation).execute_queued(request_body, NOW)

    run = runs.rows[running.run_id]
    assert (generation.requested, run.results[0], run.status) == (
        frozenset({AnalysisRegion.EVALUATION}),
        settled,
        MeetingRunStatus.TERMINAL,
    )
