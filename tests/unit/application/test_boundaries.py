import asyncio
import logging
from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.application.services.boundaries import Outcome, on_error, translates
from heymoa.domain.exceptions import DomainError


class GoneError(Exception):
    pass


class DownError(Exception):
    pass


class UnavailableError(Exception):
    pass


class Strict(BaseModel):
    count: int


def _raising(error: BaseException) -> Any:
    async def work() -> None:
        raise error

    return work


async def _ok() -> None:
    return None


def _messages(caplog: Any, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno == level]


async def test_성공하면_DONE_입니다() -> None:
    assert await on_error()(_ok)() is Outcome.DONE


async def test_skip_예외는_INFO_한_줄과_SKIPPED_입니다(caplog: Any) -> None:
    with caplog.at_level(logging.INFO):
        outcome = await on_error(skip=(GoneError,))(_raising(GoneError()))()

    assert (outcome, len(_messages(caplog, logging.INFO))) == (Outcome.SKIPPED, 1)


async def test_retry_예외는_WARNING_과_RETRY_입니다(caplog: Any) -> None:
    with caplog.at_level(logging.INFO):
        outcome = await on_error(retry=(DownError,))(_raising(DownError()))()

    assert (outcome, len(_messages(caplog, logging.WARNING))) == (Outcome.RETRY, 1)


async def test_retry_가_이어지면_첫_줄만_WARNING_으로_남습니다(caplog: Any) -> None:
    work = on_error(retry=(DownError,))(_raising(DownError()))

    with caplog.at_level(logging.INFO):
        for _ in range(3):
            await work()

    assert len(_messages(caplog, logging.WARNING)) == 1


async def test_retry_뒤_성공하면_회복_줄에_실패_횟수를_남깁니다(caplog: Any) -> None:
    calls = 0

    async def flaky() -> None:
        nonlocal calls
        calls += 1
        if calls <= 3:
            raise DownError

    work = on_error(retry=(DownError,))(flaky)
    with caplog.at_level(logging.INFO):
        for _ in range(4):
            await work()

    [recovered] = _messages(caplog, logging.INFO)
    assert "failures=3" in recovered


async def test_회복_뒤의_retry_는_다시_WARNING_으로_남깁니다(caplog: Any) -> None:
    fail = [True]

    async def flaky() -> None:
        if fail[0]:
            raise DownError

    work = on_error(retry=(DownError,))(flaky)
    with caplog.at_level(logging.INFO):
        await work()
        fail[0] = False
        await work()
        fail[0] = True
        await work()

    assert len(_messages(caplog, logging.WARNING)) == 2


async def test_그_밖의_예외는_ERROR_와_위치와_FAILED_입니다(caplog: Any) -> None:
    with caplog.at_level(logging.INFO):
        outcome = await on_error(retry=(DownError,))(_raising(RuntimeError("secret")))()

    [line] = _messages(caplog, logging.ERROR)
    assert (outcome, "where=" in line, "secret" in line) == (Outcome.FAILED, True, False)


async def test_스키마_거절은_필드를_남깁니다(caplog: Any) -> None:
    async def parse() -> None:
        Strict.model_validate({"count": "many"})

    with caplog.at_level(logging.ERROR):
        await on_error()(parse)()

    assert "fields=count:int_parsing" in caplog.records[0].getMessage()


async def test_같은_위치의_스택은_처음_한_번만_남깁니다(caplog: Any) -> None:
    async def broken() -> None:
        raise KeyError("x")

    work = on_error()(broken)
    with caplog.at_level(logging.ERROR):
        await work()
        await work()

    first, second = _messages(caplog, logging.ERROR)
    assert ("Traceback" in first, "Traceback" in second) == (True, False)


async def test_바깥_취소는_그대로_올립니다() -> None:
    started = asyncio.Event()

    async def wait() -> None:
        started.set()
        await asyncio.sleep(60)

    task = asyncio.create_task(on_error()(wait)())
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_바깥이_아닌_취소는_그_항목의_실패입니다(caplog: Any) -> None:
    async def inner() -> None:
        await asyncio.sleep(60)

    async def awaits_cancelled() -> None:
        child = asyncio.create_task(inner())
        await asyncio.sleep(0)
        child.cancel()
        await child

    with caplog.at_level(logging.ERROR):
        outcome = await on_error()(awaits_cancelled)()

    assert outcome is Outcome.FAILED


async def test_번역표의_바깥_예외를_우리_예외로_옮깁니다() -> None:
    with pytest.raises(UnavailableError):
        await translates({OSError: UnavailableError})(_raising(OSError("private-db-url")))()


async def test_번역한_예외는_원래_메시지를_싣지_않습니다() -> None:
    with pytest.raises(UnavailableError) as raised:
        await translates({OSError: UnavailableError})(_raising(OSError("private-db-url")))()

    assert "private-db-url" not in str(raised.value)


async def test_번역한_예외는_원인을_잇습니다() -> None:
    with pytest.raises(UnavailableError) as raised:
        await translates({OSError: UnavailableError})(_raising(OSError("x")))()

    assert isinstance(raised.value.__cause__, OSError)


async def test_이미_우리_말인_예외는_번역하지_않습니다() -> None:
    with pytest.raises(DomainError):
        await translates({Exception: UnavailableError})(_raising(DomainError("규칙")))()


async def test_번역표에_없는_예외는_그대로_올립니다() -> None:
    with pytest.raises(KeyError):
        await translates({OSError: UnavailableError})(_raising(KeyError("x")))()


async def test_번역은_취소를_건드리지_않습니다() -> None:
    with pytest.raises(asyncio.CancelledError):
        await translates({Exception: UnavailableError})(_raising(asyncio.CancelledError()))()


async def test_번역은_값을_그대로_돌려줍니다() -> None:
    async def answer() -> int:
        return 42

    assert await translates({OSError: UnavailableError})(answer)() == 42


def _by_note(fail: dict[str, bool]) -> Any:
    async def handle(note_id: str) -> None:
        if fail[note_id]:
            raise DownError

    return on_error(retry=(DownError,), key=lambda note_id: f"note_id={note_id}")(handle)


async def test_항목_식별자를_로그_줄에_싣습니다(caplog: Any) -> None:
    work = _by_note({"A": True})

    with caplog.at_level(logging.INFO):
        await work("A")

    assert "note_id=A" in caplog.records[0].getMessage()


async def test_retry_접기는_항목마다_따로입니다(caplog: Any) -> None:
    work = _by_note({"A": True, "B": True})

    with caplog.at_level(logging.INFO):
        for note in ("A", "B", "A", "B"):
            await work(note)

    assert len(_messages(caplog, logging.WARNING)) == 2


async def test_회복_줄은_그_항목의_실패_횟수입니다(caplog: Any) -> None:
    fail = {"A": True, "B": True}
    work = _by_note(fail)

    with caplog.at_level(logging.INFO):
        for note in ("A", "B", "A"):
            await work(note)
        fail["A"] = False
        await work("A")

    [recovered] = _messages(caplog, logging.INFO)
    assert ("note_id=A" in recovered, "failures=2" in recovered) == (True, True)


async def test_그_밖의_실패_줄에도_항목_식별자가_있습니다(caplog: Any) -> None:
    async def handle(note_id: str) -> None:
        raise RuntimeError

    with caplog.at_level(logging.ERROR):
        await on_error(key=lambda note_id: f"note_id={note_id}")(handle)("A")

    assert "note_id=A" in caplog.records[0].getMessage()
