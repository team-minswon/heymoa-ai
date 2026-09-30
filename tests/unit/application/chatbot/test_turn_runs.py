"""`TurnRuns` — 사건을 스트림 엔트리로 옮기는 백그라운드 태스크.

취소·실패·드레인 전부 프레임 경계에서 판정됩니다. 스트림은 대역이고 사건은 손으로 냅니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator

import pytest

from heymoa.application.dto.turn_events import TextDelta, TurnEvent, TurnFailed, TurnFinished
from heymoa.application.services.turn_runs import TurnRuns
from heymoa.domain.exceptions import DomainError, DrainingError
from tests.doubles.ports import Stream

TURN = "0K9TURN000001"
OTHER = "0K9TURN000002"
CHAT = "0K9CHAT000001"


def _wire(event: TurnEvent) -> tuple[str, str]:
    """이름과 본문만 있으면 됩니다. 실제 변환은 presentation 이 갖고 그쪽 테스트가 봅니다."""
    if isinstance(event, TextDelta):
        return "token", event.delta
    if isinstance(event, TurnFailed):
        return "error", str(event.cause)
    return "message_end", ""


class _Source:
    """사건을 내면서 자기가 닫혔는지 기억합니다."""

    def __init__(self, events: list[TurnEvent], *, gap: float = 0.0) -> None:
        self._events = events
        self._gap = gap
        self.closed = False
        self.yielded = 0

    async def events(self) -> AsyncGenerator[TurnEvent, None]:
        try:
            for event in self._events:
                await asyncio.sleep(self._gap)
                self.yielded += 1
                yield event
        finally:
            self.closed = True


async def _settled(runs: TurnRuns) -> None:
    """도는 태스크가 전부 끝날 때까지입니다. `drain` 은 새 턴을 막아서 여기서 안 씁니다."""
    # 레지스트리가 비는 것을 기다립니다. 이벤트가 없어서 양보 루프입니다.
    while runs.running:  # noqa: ASYNC110
        await asyncio.sleep(0)


@pytest.fixture
def stream() -> Stream:
    return Stream()


@pytest.fixture
def runs(stream: Stream) -> TurnRuns:
    return TurnRuns(stream, _wire, watch_seconds=0.01, turn_timeout_seconds=60.0)


async def test_사건_셋이_같은_순서로_엔트리_셋이_된다(runs: TurnRuns, stream: Stream) -> None:
    source = _Source([TextDelta("가"), TextDelta("나"), TurnFinished("m", "가나")])

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [
        (TURN, "token", "가"),
        (TURN, "token", "나"),
        (TURN, "message_end", ""),
    ]


async def test_둘째_사건_전에_취소되면_첫_사건만_쓴다(runs: TurnRuns, stream: Stream) -> None:
    """취소를 본 뒤에는 아무것도 안 씁니다. server 가 이미 `turn_cancelled` 를 썼습니다."""
    source = _Source([TextDelta("가"), TextDelta("나"), TurnFinished("m", "가나")])

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    # 첫 프레임이 쓰인 뒤에 취소해야 하는 시험입니다.
    while not stream.entries:  # noqa: ASYNC110
        await asyncio.sleep(0)
    stream.cancelled.add(TURN)
    await _settled(runs)

    assert stream.names(TURN) == ["token"]


async def test_취소되면_소스가_닫힌다(runs: TurnRuns, stream: Stream) -> None:
    """닫혀야 세션과 락이 정리됩니다. 안 닫으면 다음 턴이 락에서 영영 기다립니다."""
    source = _Source([TextDelta("가"), TextDelta("나")], gap=0.01)
    stream.cancelled.add(TURN)

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert source.closed and source.yielded == 1


async def test_append_가_던지면_그_태스크만_끝나고_레지스트리에서_빠진다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = Stream(breaks=True)
    runs = TurnRuns(broken, _wire, turn_timeout_seconds=60.0)
    source = _Source([TextDelta("가"), TextDelta("나")])

    with caplog.at_level(logging.ERROR):
        runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
        await _settled(runs)

    assert runs.running == 0 and source.closed
    assert any(TURN in record.getMessage() for record in caplog.records)


async def test_한_턴의_실패가_다른_턴을_안_막는다(stream: Stream) -> None:
    class _Flaky(Stream):
        async def append(self, turn_id: str, event: str, data: str) -> None:
            if turn_id == TURN:
                raise ConnectionError("이 턴만")
            await super().append(turn_id, event, data)

    flaky = _Flaky()
    runs = TurnRuns(flaky, _wire, turn_timeout_seconds=60.0)
    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    runs.start(_Source([TextDelta("나")]).events(), turn_id=OTHER, chat_id=CHAT)
    await _settled(runs)

    assert flaky.names(OTHER) == ["token"]


async def test_소스가_사건_밖에서_터지면_error_프레임_하나로_닫는다(
    runs: TurnRuns, stream: Stream
) -> None:
    """락이나 DB 가 죽어 첫 사건도 못 낸 자리입니다. 쓸 수는 있으니 종료 프레임을 남깁니다."""

    async def broken() -> AsyncGenerator[TurnEvent, None]:
        raise RuntimeError("checkpoint DB 가 죽었습니다")
        yield  # pragma: no cover

    runs.start(broken(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [(TURN, "error", "checkpoint DB 가 죽었습니다")]


async def test_사건_밖_실패는_메시지_없이_자리를_남긴다(
    runs: TurnRuns, caplog: pytest.LogCaptureFixture
) -> None:
    """예외 메시지에는 모델 출력이나 입력이 실릴 수 있어 로그에 싣지 않습니다."""

    async def broken() -> AsyncGenerator[TurnEvent, None]:
        raise RuntimeError("checkpoint DB 가 죽었습니다")
        yield  # pragma: no cover

    with caplog.at_level(logging.ERROR, logger="heymoa.application.services.turn_runs"):
        runs.start(broken(), turn_id=TURN, chat_id=CHAT)
        await _settled(runs)

    assert [("where=" in m, "죽었습니다" in m) for m in caplog.messages] == [(True, False)]


async def test_소스의_도메인_실패는_그_코드_그대로_나간다(runs: TurnRuns, stream: Stream) -> None:
    async def refused() -> AsyncGenerator[TurnEvent, None]:
        raise DomainError("범위 밖")
        yield  # pragma: no cover

    runs.start(refused(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [(TURN, "error", "범위 밖")]


async def test_drain_은_도는_둘이_끝나야_돌아온다(runs: TurnRuns, stream: Stream) -> None:
    """드레인은 취소가 아니라 기다림입니다. 둘 다 끝까지 써야 합니다."""
    runs.start(
        _Source([TextDelta("가"), TurnFinished("m", "가")], gap=0.02).events(),
        turn_id=TURN,
        chat_id=CHAT,
    )
    runs.start(
        _Source([TextDelta("나"), TurnFinished("m", "나")], gap=0.02).events(),
        turn_id=OTHER,
        chat_id=CHAT,
    )

    await runs.drain()

    assert stream.names(TURN) == stream.names(OTHER) == ["token", "message_end"]


async def test_drain_이_시작되면_새_턴을_안_받는다(runs: TurnRuns) -> None:
    runs.start(_Source([TextDelta("가")], gap=0.05).events(), turn_id=TURN, chat_id=CHAT)
    draining = asyncio.create_task(runs.drain())
    await asyncio.sleep(0)

    with pytest.raises(DrainingError):
        runs.start(_Source([TextDelta("나")]).events(), turn_id=OTHER, chat_id=CHAT)
    await draining


async def test_끝난_태스크는_레지스트리에서_스스로_빠진다(runs: TurnRuns) -> None:
    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert runs.running == 0


async def test_청크를_기다리는_중에_중지되면_감시_간격_안에_끊고_소스를_닫는다(
    runs: TurnRuns, stream: Stream
) -> None:
    """사건이 안 오면 사건마다 보는 판정은 영영 안 돕니다. LLM 대기에 매달린 소스입니다."""
    closed = asyncio.Event()

    async def stalled() -> AsyncGenerator[TurnEvent, None]:
        try:
            yield TextDelta("가")
            await asyncio.Event().wait()
            yield TextDelta("나")  # pragma: no cover
        finally:
            closed.set()

    runs.start(stalled(), turn_id=TURN, chat_id=CHAT)
    while not stream.entries:  # noqa: ASYNC110
        await asyncio.sleep(0)
    stream.cancelled.add(TURN)

    await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert closed.is_set() and stream.names(TURN) == ["token"]


async def test_감시가_낸_것이_아닌_취소는_삼키지_않는다(runs: TurnRuns, stream: Stream) -> None:
    """종료가 턴과 감시를 같이 취소해도 턴은 취소된 채로 끝나야 합니다."""

    async def stalled() -> AsyncGenerator[TurnEvent, None]:
        yield TextDelta("가")
        await asyncio.Event().wait()
        yield TextDelta("나")  # pragma: no cover

    runs.start(stalled(), turn_id=TURN, chat_id=CHAT)
    while not stream.entries:  # noqa: ASYNC110
        await asyncio.sleep(0)
    for task in asyncio.all_tasks() - {asyncio.current_task()}:
        task.cancel()
    run = next(task for task in asyncio.all_tasks() if task.get_name() == f"turn:{TURN}")

    await asyncio.wait({run})

    assert run.cancelled()


async def test_턴_상한을_넘기면_error_프레임과_WARNING_으로_끊는다(
    stream: Stream, caplog: pytest.LogCaptureFixture
) -> None:
    """잠금 기한(TTL)이 지나도 턴이 돌면 같은 채팅의 다음 턴과 겹칩니다. 기한 전에 끊습니다."""
    closed = asyncio.Event()

    async def stalled() -> AsyncGenerator[TurnEvent, None]:
        try:
            yield TextDelta("가")
            await asyncio.Event().wait()
            yield TextDelta("나")  # pragma: no cover
        finally:
            closed.set()

    runs = TurnRuns(stream, _wire, watch_seconds=0.01, turn_timeout_seconds=0.05)
    with caplog.at_level(logging.WARNING):
        runs.start(stalled(), turn_id=TURN, chat_id=CHAT)
        await asyncio.wait_for(_settled(runs), timeout=1)

    assert (closed.is_set(), stream.names(TURN)) == (True, ["token", "error"])
    assert f"chat_id={CHAT} turn_id={TURN}" in caplog.text
