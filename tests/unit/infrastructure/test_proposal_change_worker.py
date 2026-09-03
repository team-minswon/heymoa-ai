"""피드 worker 루프 — 주기 하나가 죽어도 다음 주기가 도는가.

**여기서 멈추면 아무도 안 알려줍니다.** dispatch 와 다른 task 라 이 루프가 조용히 끝나면
후보 색인만 얼어붙고 lane 은 계속 초록으로 돕니다 — 그 상태에서는 신선도 판정이 후보를
전부 빼서 모델이 CREATE 밖에 못 합니다.
"""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.proposal_changes import FeedNoteReport, FeedTickReport
from heymoa.infrastructure.workers.proposal_changes import ProposalChangeWorker

NOTE = parse_tsid("0K9GVJT2C4Q2A")
REPORT = FeedTickReport((FeedNoteReport(NOTE, drained=2),))


class _ScriptedService:
    def __init__(self, steps: list[FeedTickReport | BaseException]) -> None:
        self.steps = steps
        self.calls = 0

    async def tick(self) -> FeedTickReport:
        self.calls += 1
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class _RecordingObserver:
    def __init__(self) -> None:
        self.reports: list[FeedTickReport] = []
        self.failures: list[str] = []

    def report_tick(self, report: FeedTickReport) -> None:
        self.reports.append(report)

    def report_failure(self, error: BaseException) -> None:
        self.failures.append(type(error).__name__)


def _stop_after(calls: int) -> Callable[[float], Awaitable[None]]:
    slept = 0

    async def sleep(interval: float) -> None:
        nonlocal slept
        slept += 1
        if slept == calls:
            raise asyncio.CancelledError

    return sleep


def _worker(
    service: _ScriptedService, observer: _RecordingObserver, *, ticks: int = 1
) -> ProposalChangeWorker:
    return ProposalChangeWorker(service, observer, interval_seconds=5.0, sleep=_stop_after(ticks))


async def test_주기_하나가_실패해도_다음_주기를_계속합니다() -> None:
    service = _ScriptedService([RuntimeError("DB 가 죽었습니다"), REPORT])

    with pytest.raises(asyncio.CancelledError):
        await _worker(service, _RecordingObserver(), ticks=2).run()

    assert service.calls == 2


async def test_실패한_주기를_실패로_보고합니다() -> None:
    """보고가 없으면 색인이 멈춘 것이 정상 주기로 집계됩니다."""
    observer = _RecordingObserver()

    with pytest.raises(asyncio.CancelledError):
        await _worker(_ScriptedService([RuntimeError("DB 가 죽었습니다")]), observer).run()

    assert observer.failures == ["RuntimeError"]


async def test_실패한_주기를_정상_보고로_세지_않습니다() -> None:
    observer = _RecordingObserver()

    with pytest.raises(asyncio.CancelledError):
        await _worker(_ScriptedService([RuntimeError("DB 가 죽었습니다")]), observer).run()

    assert observer.reports == []


async def test_끝난_주기를_보고합니다() -> None:
    observer = _RecordingObserver()

    with pytest.raises(asyncio.CancelledError):
        await _worker(_ScriptedService([REPORT]), observer).run()

    assert observer.reports == [REPORT]


async def test_취소는_삼키지_않고_전파합니다() -> None:
    """종료 신호를 실패로 세면 내려가는 프로세스가 주기를 한 번 더 돕니다."""
    service = _ScriptedService([asyncio.CancelledError()])

    with pytest.raises(asyncio.CancelledError):
        await _worker(service, _RecordingObserver()).run()

    assert service.calls == 1


async def test_취소를_주기_실패로_보고하지_않습니다() -> None:
    observer = _RecordingObserver()

    with pytest.raises(asyncio.CancelledError):
        await _worker(_ScriptedService([asyncio.CancelledError()]), observer).run()

    assert observer.failures == []
