"""dispatch 격리 로그의 레벨 — 일시 실패는 WARNING, 60초 이어지면 ERROR 한 번."""

import logging
from datetime import UTC, datetime

import pytest
from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgresses
from tests.unit.application.live.dispatch.data import NOTE, RUN, _discovery, _page
from tests.unit.application.live.dispatch.fakes import _FailingSource, _service

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto, MeetingDiscoveryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.services.live_dispatch.live_dispatch_service import LiveDispatchService

ISOLATED = "실시간 note 처리를 격리했습니다"


class _BrokenState(FakeLiveProgresses):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        raise self._error


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _levels(caplog: pytest.LogCaptureFixture) -> list[int]:
    return [record.levelno for record in caplog.records if ISOLATED in record.getMessage()]


@pytest.mark.parametrize(
    "error", [TimeoutError(), ConnectionResetError(), LiveRetryableError("5xx", status=503)]
)
async def test_일시_실패_격리는_WARNING입니다(
    caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    with caplog.at_level(logging.DEBUG):
        await _service(repository=_BrokenState(error)).tick()

    assert _levels(caplog) == [logging.WARNING]


async def test_일시_실패가_아닌_격리는_ERROR입니다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        await _service(repository=_BrokenState(RuntimeError("코드 결함"))).tick()

    assert _levels(caplog) == [logging.ERROR]


async def test_60초_이어진_일시_실패는_60초에_ERROR를_한_번_냅니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()
    service = _service(repository=_BrokenState(TimeoutError()), monotonic=clock)

    escalated = await _escalated_at(service, clock, caplog, 0, 30, 59.9, 60, 61, 300)

    assert escalated == [60]


async def _escalated_at(
    service: LiveDispatchService,
    clock: _Clock,
    caplog: pytest.LogCaptureFixture,
    *seconds: float,
) -> list[float]:
    escalated: list[float] = []
    with caplog.at_level(logging.DEBUG):
        for second in seconds:
            clock.now = second
            caplog.clear()
            await service.tick()
            if logging.ERROR in _levels(caplog):
                escalated.append(second)
    return escalated


class _FlakyDiscovery(FakeLiveSource):
    """대본이 `True` 인 tick 에 활성 회의 목록을 못 읽습니다."""

    def __init__(self, *failures: bool) -> None:
        super().__init__((_discovery(),), {NOTE: _page()})
        self._failures = list(failures)

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        if self._failures.pop(0):
            raise LiveRetryableError("discovery 5xx", status=503)
        return self.discoveries


async def test_discovery가_실패한_tick은_이어진_실패를_끊지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """목록을 못 읽은 것은 회의가 빠진 것이 아닙니다."""
    clock = _Clock()
    service = _service(
        source=_FlakyDiscovery(False, True, False, False),
        repository=_BrokenState(TimeoutError()),
        monotonic=clock,
    )

    escalated = await _escalated_at(service, clock, caplog, 0, 20, 40, 60)

    assert escalated == [60]


class _AlternatingState(FakeLiveProgresses):
    """홀수 번째 상태 읽기만 실패합니다. 나머지 tick 은 뒤 단계에서 실패 보고로 끝납니다."""

    def __init__(self) -> None:
        super().__init__()
        self._calls = 0

    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        self._calls += 1
        if self._calls % 2:
            raise TimeoutError
        return await super().find_state_by_note_id(note_id)


async def test_실패_보고로_끝난_tick은_이어진_실패를_끊지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """예외가 보고 값으로 바뀌었을 뿐 그 회의는 회복하지 않았습니다."""
    clock = _Clock()
    service = _service(
        source=_FailingSource(LiveRetryableError("segments 5xx", status=503)),
        repository=_AlternatingState(),
        monotonic=clock,
    )

    escalated = await _escalated_at(service, clock, caplog, 0, 20, 40, 60, 80)

    assert escalated == [80]


class _Alternating(FakeLiveProgresses):
    """다른 인스턴스와 번갈아 처리합니다. 대본이 참이면 그 tick 에 상태를 못 읽고, 거짓이면 남이 연 시도가 보입니다."""

    def __init__(self, *failures: bool) -> None:
        super().__init__()
        self._failures = list(failures)

    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        if self._failures.pop(0):
            raise TimeoutError
        return LiveNoteStateDto(None, AttemptDto(RUN, NOTE, 1, 1, started_at=datetime.now(UTC)))


async def test_남이_처리_중이던_tick은_이어진_실패를_끊지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """**인스턴스가 둘이면 번갈아 처리합니다.** 놓친 tick 에 풀면 60초가 영영 안 찹니다."""
    clock = _Clock()
    service = _service(
        repository=_Alternating(True, False, True, False, True),
        monotonic=clock,
        clock=lambda: datetime.now(UTC),
    )

    with caplog.at_level(logging.DEBUG):
        for second in (0, 20, 40, 50, 60):
            clock.now = second
            await service.tick()

    assert _levels(caplog) == [logging.WARNING, logging.ERROR]
