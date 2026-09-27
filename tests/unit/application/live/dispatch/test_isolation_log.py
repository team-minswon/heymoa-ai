"""dispatch 격리 로그의 레벨 — 일시 실패는 WARNING, 60초 이어지면 ERROR 한 번."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from tests.doubles.live_progress.repository import FakeLiveProgressRepository
from tests.unit.application.live.dispatch.fakes import _service

from heymoa.application.dto.live.dispatch import LiveNoteState
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.locking import SingleFlight

ISOLATED = "실시간 note 처리를 격리했습니다"


class _BrokenState(FakeLiveProgressRepository):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    async def load_state(self, note_id: Tsid) -> LiveNoteState:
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


async def test_60초_이어진_일시_실패는_ERROR를_한_번_냅니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()
    service = _service(repository=_BrokenState(TimeoutError()), monotonic=clock)

    with caplog.at_level(logging.DEBUG):
        for second in (0, 30, 59, 60, 61, 300):
            clock.now = second
            await service.tick()

    assert _levels(caplog) == [logging.WARNING, logging.ERROR]


class _SharedLock(SingleFlight):
    """다른 인스턴스와 잠금을 나눠 잡습니다. 대본이 `False` 면 그 tick 은 남이 잡았습니다."""

    def __init__(self, *claims: bool) -> None:
        self._claims = list(claims)

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield self._claims.pop(0)


async def test_남이_잠금을_잡은_tick은_이어진_실패를_끊지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """**인스턴스가 둘이면 잠금을 번갈아 잡습니다.** 놓친 tick 에 풀면 60초가 영영 안 찹니다."""
    clock = _Clock()
    service = _service(
        repository=_BrokenState(TimeoutError()),
        running=_SharedLock(True, False, True, False, True),
        monotonic=clock,
    )

    with caplog.at_level(logging.DEBUG):
        for second in (0, 20, 40, 50, 60):
            clock.now = second
            await service.tick()

    assert _levels(caplog) == [logging.WARNING, logging.ERROR]
