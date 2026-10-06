"""큐로 온 회의 분석 실행 — 실행 담당·재전달·끊긴 실행 재시작 (APP-751, APP-766).

HTTP 경로와 같은 run·담당 위에서 돕니다. 다른 것은 셋입니다 — 결과를 보냈는지를 돌려주어
소비자가 그때만 메시지를 지우고, 끊긴 실행은 한 번 처음부터 다시 돌고, 큐 대기를 남깁니다.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import httpx
import pytest

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto, MeetingRunStatus
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from tests.doubles.ports import idle_indexing
from tests.doubles.run_claims import claim, reclaim_expired, releases
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_analysis_runs as storage
from tests.integration.test_meeting_execution import Generation, Notifier

factory = storage.factory
database = storage.database
meeting = storage.meeting
job = storage.job

REQUESTED_AT = datetime(2026, 9, 29, 10, tzinfo=UTC)


@pytest.fixture
def request_body(job: Any) -> Any:
    from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto

    return MeetingAnalysisRequestDto(
        job.request_id, job.inputs, job.requested, job.callback, job.reader
    )


@pytest.fixture
def setup(
    database: TransactionRunner, factory: Any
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
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
        clock=lambda: REQUESTED_AT + timedelta(seconds=90),
    )
    return service, generation, notifier


async def test_새_요청은_생성하고_전달한_뒤_참입니다(
    setup: Any, request_body: Any, caplog: Any
) -> None:
    service, generation, notifier = setup

    with caplog.at_level(logging.INFO):
        assert await service.execute_queued(request_body, REQUESTED_AT) is True

    assert len(generation.calls) == 2 and len(notifier.calls) == 1
    started = [r.getMessage() for r in caplog.records if "회의 분석 실행 시작" in r.getMessage()]
    assert len(started) == 1 and "queued_ms=90000" in started[0]
    assert f"request_id={request_body.request_id}" in started[0]


async def test_시작과_종결_로그에_요청_ID_를_남깁니다(
    setup: Any, request_body: Any, caplog: Any
) -> None:
    """큐 메시지와 server 요청은 request_id 로 이어집니다. run_id 만 있으면 DB 를 뒤져야 대조됩니다."""
    service, _, _ = setup

    with caplog.at_level(logging.INFO):
        await service.execute_queued(request_body, REQUESTED_AT)

    lines = [r.getMessage() for r in caplog.records if "회의 분석 종결" in r.getMessage()]
    assert len(lines) == 1 and f"request_id={request_body.request_id}" in lines[0]


async def test_다른_태스크의_담당이_남았으면_생성도_전달도_없이_거짓입니다(
    database: TransactionRunner, setup: Any, factory: Any, request_body: Any
) -> None:
    service, generation, notifier = setup
    runs = MeetingAnalysisRunDao(database)
    run = await service.accept(request_body)
    await runs.update(run.run_id, claim(Tsid(77), 150))

    assert await service.execute_queued(request_body, REQUESTED_AT) is False

    assert generation.calls == [] and notifier.calls == []


async def test_종결한_요청은_보관_결과를_다시_보내고_참입니다(
    setup: Any, request_body: Any
) -> None:
    service, generation, notifier = setup
    await service.execute_queued(request_body, REQUESTED_AT)
    before = list(generation.calls)

    assert await service.execute_queued(request_body, REQUESTED_AT) is True

    assert generation.calls == before
    assert len(notifier.calls) == 2 and notifier.calls[0][0] == notifier.calls[1][0]


async def test_server_에_본문이_없어도_보관된_종결_결과를_같은_주소로_다시_보냅니다(
    setup: Any, request_body: Any
) -> None:
    service, _, notifier = setup
    await service.execute_queued(request_body, REQUESTED_AT)

    assert await service.resend_archived(request_body.request_id, _target) is True

    [(first, _), (again, target)] = notifier.calls
    assert first == again and target == CallbackTarget(request_body.callback.url, "token")


async def test_보관된_실행이_없으면_server_에_본문이_없을_때_보내지_않고_지웁니다(
    setup: Any, request_body: Any
) -> None:
    service, _, notifier = setup

    assert await service.resend_archived(request_body.request_id, _target) is True

    assert notifier.calls == []


def _target(url: str) -> CallbackTarget | None:
    return CallbackTarget(url, "token")


async def test_전달이_실패하면_예외를_올려_메시지를_남깁니다(setup: Any, request_body: Any) -> None:
    service, _, notifier = setup
    notifier.fail = True

    with pytest.raises(OSError, match="ACK lost"):
        await service.execute_queued(request_body, REQUESTED_AT)


async def test_끊긴_실행은_정해진_영역을_두고_남은_영역만_다시_돕니다(
    setup: Any, request_body: Any
) -> None:
    service, generation, notifier = setup
    generation.crash = True
    with pytest.raises(RuntimeError, match="process stopped"):
        await service.execute_queued(request_body, REQUESTED_AT)
    crashed = generation.calls[0][0]
    generation.crash = False

    assert await service.execute_queued(request_body, REQUESTED_AT) is True

    assert [region for _, region in generation.calls] == [
        AnalysisRegion.RELATIONS,
        AnalysisRegion.EVALUATION,
        AnalysisRegion.EVALUATION,
    ]
    [(run, _)] = notifier.calls
    assert run.status is MeetingRunStatus.TERMINAL and run.run_id == crashed
    assert all(
        item.failure is None or item.failure.code != "EXECUTION_INTERRUPTED" for item in run.results
    )


async def test_두_번째로_끊기면_중단으로_종결해_보냅니다(setup: Any, request_body: Any) -> None:
    service, generation, notifier = setup
    generation.crash = True
    for _ in range(2):
        with pytest.raises(RuntimeError, match="process stopped"):
            await service.execute_queued(request_body, REQUESTED_AT)
    before = list(generation.calls)

    assert await service.execute_queued(request_body, REQUESTED_AT) is True

    assert generation.calls == before, "다시 돌리는 것은 한 번뿐입니다"
    [(run, _)] = notifier.calls
    assert "EXECUTION_INTERRUPTED" in {item.failure.code for item in run.results if item.failure}


async def test_HTTP_경로의_끊긴_실행은_지금처럼_중단으로_종결합니다(
    database: TransactionRunner, factory: Any, request_body: Any
) -> None:
    """롤아웃 동안 HTTP 접수가 남습니다. 그쪽 동작은 바꾸지 않습니다."""
    runs = MeetingAnalysisRunDao(database)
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
    generation.crash = True
    with pytest.raises(RuntimeError):
        await service.execute(request_body)
    generation.crash = False

    run = await service.execute(request_body)

    assert "EXECUTION_INTERRUPTED" in {item.failure.code for item in run.results if item.failure}


async def _cancel_mid_run(
    service: MeetingExecutionService, generation: Generation, request: Any
) -> None:
    generation.entered = anyio.Event()
    generation.release = anyio.Event()
    task = asyncio.create_task(service.execute_queued(request, REQUESTED_AT))
    await generation.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    generation.release = None


async def test_종료로_끊긴_실행은_재시작_횟수를_쓰지_않고_접수로_돌립니다(
    setup: Any, request_body: Any
) -> None:
    service, generation, _ = setup

    await _cancel_mid_run(service, generation, request_body)

    run = await service.accept(request_body)
    assert (run.status, run.restarted, run.results) == (MeetingRunStatus.ACCEPTED, False, ())


async def test_두_번_연달아_종료돼도_다음_수신은_결과를_냅니다(
    setup: Any, request_body: Any
) -> None:
    service, generation, notifier = setup
    await _cancel_mid_run(service, generation, request_body)
    await _cancel_mid_run(service, generation, request_body)

    assert await service.execute_queued(request_body, REQUESTED_AT) is True

    [(run, _)] = notifier.calls
    assert run.status is MeetingRunStatus.TERMINAL
    assert "EXECUTION_INTERRUPTED" not in {i.failure.code for i in run.results if i.failure}


async def test_인수된_뒤_종료되면_현재_소유자의_실행을_그대로_둡니다(
    database: TransactionRunner, request_body: Any, caplog: Any
) -> None:
    """담당 길이를 음수로 두어 시작하자마자 만료된 실행을 다른 owner 가 넘겨받은 모양입니다."""
    runs = MeetingAnalysisRunDao(database)
    generation = Generation()
    service = MeetingExecutionService(
        runs,
        generation,
        Notifier(runs),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=-1,
    )
    generation.entered = anyio.Event()
    generation.release = anyio.Event()
    task = asyncio.create_task(service.execute_queued(request_body, REQUESTED_AT))
    await generation.entered.wait()
    run_id = generation.calls[0][0]
    assert await runs.try_update(run_id, reclaim_expired) is not None
    taken = await runs.update(run_id, claim(new_tsid(), RUN_LEASE))

    task.cancel()
    with caplog.at_level(logging.INFO), pytest.raises(asyncio.CancelledError):
        await task

    assert await runs.find_by_id(run_id) == taken
    assert "다른 소유자" in caplog.text and "못 되돌렸습니다" not in caplog.text


async def test_종료_정리가_실패하면_WARN_만_남기고_취소를_올립니다(
    database: TransactionRunner, request_body: Any, caplog: Any
) -> None:
    class BrokenRelease(MeetingAnalysisRunDao):
        async def update(
            self,
            run_id: Tsid,
            change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
        ) -> MeetingAnalysisRunDto:
            before = await self.find_by_id(run_id)
            if before is not None and releases(before, change):
                raise OSError("db down")
            return await super().update(run_id, change)

    runs = BrokenRelease(database)
    generation = Generation()
    service = MeetingExecutionService(
        runs,
        generation,
        Notifier(runs),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )

    with caplog.at_level(logging.WARNING):
        await _cancel_mid_run(service, generation, request_body)

    run = await runs.find_by_id(generation.calls[0][0])
    assert run is not None
    assert (run.status, run.is_claimed(datetime.now(UTC))) == (MeetingRunStatus.RUNNING, True), (
        "못 되돌렸으니 다음 수신이 담당 기한 만료 뒤에 끊긴 실행으로 넘겨받습니다"
    )
    assert "OSError" in caplog.text


def _answering(database: TransactionRunner, client: httpx.AsyncClient) -> MeetingExecutionService:
    return MeetingExecutionService(
        MeetingAnalysisRunDao(database),
        Generation(),
        HttpMeetingResultNotifier(client),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
    )


@pytest.mark.parametrize("status", [400, 404, 409])
async def test_다시_보내도_같은_거절이면_종결로_두고_메시지를_닫습니다(
    database: TransactionRunner, request_body: Any, status: int
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    async with httpx.AsyncClient(transport=transport) as client:
        service = _answering(database, client)

        assert await service.execute_queued(request_body, REQUESTED_AT) is True
        assert await service.execute_queued(request_body, REQUESTED_AT) is True

    run = await service.accept(request_body)
    assert run.status is MeetingRunStatus.TERMINAL


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_거절이_아닌_실패는_예외로_올려_메시지를_남깁니다(
    database: TransactionRunner, request_body: Any, status: int
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await _answering(database, client).execute_queued(request_body, REQUESTED_AT)


# --- 임대 갱신 (APP-873) ------------------------------------------------------------------

RENEWAL = LeaseRenewalPolicy(ttl_seconds=1.0, every_seconds=0.2)


def _renewing(
    runs: MeetingAnalysisRunDao, generation: Generation, notifier: Notifier
) -> MeetingExecutionService:
    return MeetingExecutionService(
        runs,
        generation,
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
        lease_seconds=RUN_LEASE,
        lease_renewal=RENEWAL,
    )


class _ReleaseBroken(MeetingAnalysisRunDao):
    """종료 정리가 실패해 RUNNING 행이 남습니다 — 갱신 중 SIGKILL 로 죽은 일꾼과 같은 흔적입니다."""

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
    ) -> MeetingAnalysisRunDto:
        before = await self.find_by_id(run_id)
        if before is not None and releases(before, change):
            raise OSError("db down")
        return await super().update(run_id, change)


async def test_갱신_중_죽은_실행은_TTL_이_지난_뒤에야_다른_일꾼이_재시작_인수합니다(
    database: TransactionRunner, setup: Any, request_body: Any
) -> None:
    """임대가 마지막 갱신 + TTL 에 끝나므로 인수는 첫 재가시(마지막 연장 + 가시성)에 일어납니다."""
    dead_runs = _ReleaseBroken(database)
    dead_generation = Generation()
    dead = _renewing(dead_runs, dead_generation, Notifier(dead_runs))
    await _cancel_mid_run(dead, dead_generation, request_body)
    survivor, generation, _ = setup

    too_early = await survivor.execute_queued(request_body, REQUESTED_AT)
    await asyncio.sleep(RENEWAL.ttl_seconds + 0.2)
    after_ttl = await survivor.execute_queued(request_body, REQUESTED_AT)

    run = await survivor.accept(request_body)
    assert (too_early, after_ttl, generation.calls != [], run.restarted) == (
        False,
        True,
        True,
        True,
    )


async def test_갱신_중_일꾼이_살아_있으면_TTL_이_지나도_다른_일꾼은_busy_입니다(
    database: TransactionRunner, setup: Any, request_body: Any
) -> None:
    """갱신이 임대를 계속 미룹니다. 갱신 없이 TTL 만 줄이면 이 실행이 선점됩니다."""
    runs = MeetingAnalysisRunDao(database)
    generation = Generation()
    generation.release = anyio.Event()
    alive = asyncio.create_task(
        _renewing(runs, generation, Notifier(runs)).execute_queued(request_body, REQUESTED_AT)
    )
    await generation.entered.wait()
    await asyncio.sleep(RENEWAL.ttl_seconds + 0.2)
    survivor, other, _ = setup

    taken = await survivor.execute_queued(request_body, REQUESTED_AT)

    generation.release.set()
    assert (taken, other.calls, await alive) == (False, [], True)


async def test_옛_판정식은_새_일꾼의_짧은_임대를_만료_뒤에만_인수합니다(
    database: TransactionRunner, factory: Any, request_body: Any, setup: Any
) -> None:
    """롤링 배포 중 옛 일꾼은 갱신을 모르지만 인수 판정(`claimed_until < DB now()`)은 같습니다."""
    service, _, _ = setup
    runs = MeetingAnalysisRunDao(database)
    run = await service.accept(request_body)
    await runs.update(run.run_id, claim(Tsid(77), RENEWAL.ttl_seconds))

    held = await runs.try_update(run.run_id, MeetingAnalysisRunDto.reclaim_expired)
    await asyncio.sleep(RENEWAL.ttl_seconds + 0.2)
    expired = await runs.try_update(run.run_id, MeetingAnalysisRunDto.reclaim_expired)

    assert (held, expired is not None and expired.status) == (None, MeetingRunStatus.ACCEPTED)
