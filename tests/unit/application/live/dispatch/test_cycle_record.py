"""주기 기록이 원장 행에 실리는지, 조립이 실패해도 주기가 그대로 도는지 봅니다."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import asyncio

import pytest

from heymoa.application.services.live.cycle_record import record_cycle
from heymoa.application.services.live_dispatch import execution


async def test_저장되는_attempt에_주기_기록이_실린다() -> None:
    repository = _RecordingRepository()

    await _service(repository=repository).tick()

    assert repository.prepared_saves[0].record == record_cycle(_result()).model_dump(mode="json")


async def test_조립이_실패해도_attempt는_그대로_처리로_선다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(execution, "record_cycle", _explode)

    report = await _service().tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_조립_실패는_오류_종류만_원장에_남기고_보고에_유형이_실린다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(execution, "record_cycle", _explode)
    repository = _RecordingRepository()

    report = await _service(repository=repository).tick()

    assert (repository.prepared_saves[0].record, report.notes[0].cycle_record_error_type) == (
        {"schema_version": 1, "error": "RuntimeError"},
        "RuntimeError",
    )


def test_주기_취소는_기록_실패로_접히지_않고_올라간다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`except Exception` 이 `BaseException` 으로 넓어지면 취소된 주기가 성공으로 보입니다."""
    monkeypatch.setattr(execution, "record_cycle", _cancel)

    with pytest.raises(asyncio.CancelledError):
        execution._build_cycle_record(_result())


def _explode(result: object) -> object:
    raise RuntimeError("기록 조립이 깨졌습니다")


def _cancel(result: object) -> object:
    raise asyncio.CancelledError
