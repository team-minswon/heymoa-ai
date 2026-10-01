"""큐로 온 회의 분석 실행 — 실행 임대·재전달·끊긴 실행 재시작 (APP-751, APP-766).

HTTP 경로와 같은 run·임대 위에서 돕니다. 다른 것은 셋입니다 — 결과를 보냈는지를 돌려주어
소비자가 그때만 메시지를 지우고, 끊긴 실행은 한 번 처음부터 다시 돌고, 큐 대기를 남깁니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import httpx
import pytest

from heymoa.application.dto.meeting_analysis.run import MeetingRun, MeetingRunStatus
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from tests.doubles.ports import Running, idle_indexing
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_analysis_runs as storage
from tests.integration.test_meeting_execution import Generation, Notifier

factory = storage.factory
meeting = storage.meeting
job = storage.job

REQUESTED_AT = datetime(2026, 9, 29, 10, tzinfo=UTC)


class Blocked(SingleFlight):
    """다른 태스크가 같은 요청을 쥐고 있습니다."""

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield False


@pytest.fixture
def request_body(job: Any) -> Any:
    from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest

    return MeetingAnalysisRequest(
        job.request_id, job.inputs, job.requested, job.callback, job.reader
    )


@pytest.fixture
def setup(factory: Any) -> tuple[MeetingExecution, Generation, Notifier]:
    runs = PgMeetingRuns(factory)
    generation = Generation()
    notifier = Notifier(runs)
    service = MeetingExecution(
        runs,
        Blocked(),  # HTTP 경로의 자리입니다. 큐 경로는 이것을 쓰지 않아야 합니다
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


async def test_다른_태스크의_임대가_남았으면_생성도_전달도_없이_거짓입니다(
    setup: Any, factory: Any, request_body: Any
) -> None:
    service, generation, notifier = setup
    runs = PgMeetingRuns(factory)
    run = await service.accept(request_body)
    await runs.start(run.run_id, Tsid(77), 150)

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


async def test_전달이_실패하면_예외를_올려_메시지를_남깁니다(setup: Any, request_body: Any) -> None:
    service, _, notifier = setup
    notifier.fail = True

    with pytest.raises(OSError, match="ACK lost"):
        await service.execute_queued(request_body, REQUESTED_AT)


async def test_끊긴_실행은_처음부터_한_번_다시_돕니다(setup: Any, request_body: Any) -> None:
    service, generation, notifier = setup
    generation.crash = True
    with pytest.raises(RuntimeError, match="process stopped"):
        await service.execute_queued(request_body, REQUESTED_AT)
    crashed = generation.calls[0][0]
    generation.crash = False

    assert await service.execute_queued(request_body, REQUESTED_AT) is True

    assert len(generation.calls) == 4, "처음 영역부터 다시 생성합니다"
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
    factory: Any, request_body: Any
) -> None:
    """롤아웃 동안 HTTP 접수가 남습니다. 그쪽 동작은 바꾸지 않습니다."""
    runs = PgMeetingRuns(factory)
    generation = Generation()
    notifier = Notifier(runs)
    service = MeetingExecution(
        runs,
        Running(),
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


async def _cancel_mid_run(service: MeetingExecution, generation: Generation, request: Any) -> None:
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


async def test_종료_정리가_실패하면_WARN_만_남기고_취소를_올립니다(
    factory: Any, request_body: Any, caplog: Any
) -> None:
    class BrokenRelease(PgMeetingRuns):
        async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
            raise OSError("db down")

    runs = BrokenRelease(factory)
    generation = Generation()
    service = MeetingExecution(
        runs,
        Blocked(),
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

    run = await runs.load(generation.calls[0][0])
    assert run is not None
    assert (run.status, run.is_leased(datetime.now(UTC))) == (MeetingRunStatus.RUNNING, True), (
        "못 되돌렸으니 다음 수신이 임대 만료 뒤에 끊긴 실행으로 넘겨받습니다"
    )
    assert "OSError" in caplog.text


def _answering(factory: Any, client: httpx.AsyncClient) -> MeetingExecution:
    return MeetingExecution(
        PgMeetingRuns(factory),
        Blocked(),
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
    factory: Any, request_body: Any, status: int
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    async with httpx.AsyncClient(transport=transport) as client:
        service = _answering(factory, client)

        assert await service.execute_queued(request_body, REQUESTED_AT) is True
        assert await service.execute_queued(request_body, REQUESTED_AT) is True

    run = await service.accept(request_body)
    assert run.status is MeetingRunStatus.TERMINAL


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_거절이_아닌_실패는_예외로_올려_메시지를_남깁니다(
    factory: Any, request_body: Any, status: int
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await _answering(factory, client).execute_queued(request_body, REQUESTED_AT)
