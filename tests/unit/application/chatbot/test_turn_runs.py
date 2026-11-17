"""`TurnRunService` — 사건을 스트림 엔트리로 옮기는 백그라운드 태스크.

취소·실패·드레인 전부 프레임 경계에서 판정됩니다. 스트림은 대역이고 사건은 손으로 냅니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

import pytest

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ThinkingDelta,
    TurnEvent,
    TurnFailed,
    TurnFinished,
)
from heymoa.application.policies.failures import code_of
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.domain.exceptions import CapacityError, DomainError, DrainingError
from heymoa.domain.value_objects.chat.approval import ApprovalRequestVo
from tests.doubles.ports import Stream

TURN = "0K9TURN000001"
OTHER = "0K9TURN000002"
CHAT = "0K9CHAT000001"
OTHER_CHAT = "0K9CHAT000002"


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


async def _settled(runs: TurnRunService) -> None:
    """도는 태스크가 전부 끝날 때까지입니다. `drain` 은 새 턴을 막아서 여기서 안 씁니다."""
    # 레지스트리가 비는 것을 기다립니다. 이벤트가 없어서 양보 루프입니다.
    while runs.running:  # noqa: ASYNC110
        await asyncio.sleep(0)


@pytest.fixture
def stream() -> Stream:
    return Stream()


@pytest.fixture
async def runs(stream: Stream) -> AsyncIterator[TurnRunService]:
    """취소 구독과 주기 확인이 도는 서비스입니다. 앱 수명 주기처럼 `watching` 안에서 씁니다."""
    service = TurnRunService(stream, _wire, sweep_seconds=0.01, turn_timeout_seconds=60.0)
    async with service.watching():
        yield service


async def test_사건_셋이_같은_순서로_엔트리_셋이_된다(runs: TurnRunService, stream: Stream) -> None:
    source = _Source([TextDelta("가"), TextDelta("나"), TurnFinished("m", "가나")])

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [
        (TURN, "token", "가"),
        (TURN, "token", "나"),
        (TURN, "message_end", ""),
    ]


async def test_둘째_사건_전에_취소되면_첫_사건만_쓴다(runs: TurnRunService, stream: Stream) -> None:
    """취소를 본 뒤에는 아무것도 안 씁니다. server 가 이미 `turn_cancelled` 를 썼습니다."""
    source = _Source([TextDelta("가"), TextDelta("나"), TurnFinished("m", "가나")])

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    # 첫 프레임이 쓰인 뒤에 취소해야 하는 시험입니다.
    while not stream.entries:  # noqa: ASYNC110
        await asyncio.sleep(0)
    stream.cancelled.add(TURN)
    await _settled(runs)

    assert stream.names(TURN) == ["token"]


async def test_취소되면_소스가_닫힌다(runs: TurnRunService, stream: Stream) -> None:
    """닫혀야 세션과 락이 정리됩니다. 안 닫으면 다음 턴이 락에서 영영 기다립니다."""
    source = _Source([TextDelta("가"), TextDelta("나")], gap=0.01)
    stream.cancelled.add(TURN)

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    # 첫 사건 전에 주기 확인이 끊을 수도, 첫 쓰기가 키를 보고 멈출 수도 있습니다. 둘 다 소스를 닫습니다.
    assert source.closed and source.yielded <= 1


async def test_append_가_던지면_그_태스크만_끝나고_레지스트리에서_빠진다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = Stream(breaks=True)
    runs = TurnRunService(broken, _wire, turn_timeout_seconds=60.0, terminal_retry=())
    source = _Source([TextDelta("가"), TextDelta("나")])

    with caplog.at_level(logging.ERROR):
        runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
        await _settled(runs)

    assert runs.running == 0 and source.closed
    assert any(TURN in record.getMessage() for record in caplog.records)


async def test_한_턴의_실패가_다른_턴을_안_막는다(stream: Stream) -> None:
    class _Flaky(Stream):
        async def append(self, turn_id: str, event: str, data: str) -> bool:
            if turn_id == TURN:
                raise ConnectionError("이 턴만")
            return await super().append(turn_id, event, data)

    flaky = _Flaky()
    runs = TurnRunService(flaky, _wire, turn_timeout_seconds=60.0, terminal_retry=())
    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    runs.start(_Source([TextDelta("나")]).events(), turn_id=OTHER, chat_id=CHAT)
    await _settled(runs)

    assert flaky.names(OTHER) == ["token"]


async def test_소스가_사건_밖에서_터지면_error_프레임_하나로_닫는다(
    runs: TurnRunService, stream: Stream
) -> None:
    """락이나 DB 가 죽어 첫 사건도 못 낸 자리입니다. 쓸 수는 있으니 종료 프레임을 남깁니다."""

    async def broken() -> AsyncGenerator[TurnEvent, None]:
        raise RuntimeError("checkpoint DB 가 죽었습니다")
        yield  # pragma: no cover

    runs.start(broken(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [(TURN, "error", "checkpoint DB 가 죽었습니다")]


async def test_사건_밖_실패는_메시지_없이_자리를_남긴다(
    runs: TurnRunService, caplog: pytest.LogCaptureFixture
) -> None:
    """예외 메시지에는 모델 출력이나 입력이 실릴 수 있어 로그에 싣지 않습니다."""

    async def broken() -> AsyncGenerator[TurnEvent, None]:
        raise RuntimeError("checkpoint DB 가 죽었습니다")
        yield  # pragma: no cover

    with caplog.at_level(logging.ERROR, logger="heymoa.application.services.chat.turn_run_service"):
        runs.start(broken(), turn_id=TURN, chat_id=CHAT)
        await _settled(runs)

    assert [("where=" in m, "죽었습니다" in m) for m in caplog.messages] == [(True, False)]


async def test_소스의_도메인_실패는_그_코드_그대로_나간다(
    runs: TurnRunService, stream: Stream
) -> None:
    async def refused() -> AsyncGenerator[TurnEvent, None]:
        raise DomainError("범위 밖")
        yield  # pragma: no cover

    runs.start(refused(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [(TURN, "error", "범위 밖")]


async def test_drain_은_도는_둘이_끝나야_돌아온다(runs: TurnRunService, stream: Stream) -> None:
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


async def test_drain_이_시작되면_새_턴을_안_받는다(runs: TurnRunService) -> None:
    runs.start(_Source([TextDelta("가")], gap=0.05).events(), turn_id=TURN, chat_id=CHAT)
    draining = asyncio.create_task(runs.drain())
    await asyncio.sleep(0)

    with pytest.raises(DrainingError):
        runs.start(_Source([TextDelta("나")]).events(), turn_id=OTHER, chat_id=CHAT)
    await draining


async def test_끝난_태스크는_레지스트리에서_스스로_빠진다(runs: TurnRunService) -> None:
    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert runs.running == 0


async def test_청크를_기다리는_중에_중지되면_감시_간격_안에_끊고_소스를_닫는다(
    runs: TurnRunService, stream: Stream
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


async def test_감시가_낸_것이_아닌_취소는_삼키지_않는다(
    runs: TurnRunService, stream: Stream
) -> None:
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

    runs = TurnRunService(stream, _wire, sweep_seconds=0.01, turn_timeout_seconds=0.05)
    with caplog.at_level(logging.WARNING):
        runs.start(stalled(), turn_id=TURN, chat_id=CHAT)
        await asyncio.wait_for(_settled(runs), timeout=1)

    assert (closed.is_set(), stream.names(TURN)) == (True, ["token", "error"])
    assert f"chat_id={CHAT} turn_id={TURN}" in caplog.text


async def test_턴_상한을_넘기면_TIMEOUT_코드로_닫는다(stream: Stream) -> None:
    causes: list[BaseException] = []

    def wire(event: TurnEvent) -> tuple[str, str]:
        if isinstance(event, TurnFailed):
            causes.append(event.cause)
        return _wire(event)

    async def stalled() -> AsyncGenerator[TurnEvent, None]:
        await asyncio.Event().wait()
        yield TextDelta("나")  # pragma: no cover

    runs = TurnRunService(stream, wire, sweep_seconds=0.01, turn_timeout_seconds=0.05)
    runs.start(stalled(), turn_id=TURN, chat_id=CHAT)
    await asyncio.wait_for(_settled(runs), timeout=1)

    assert [code_of(cause) for cause in causes] == ["TIMEOUT"]


# --- 몰림: 태스크당 동시 턴 상한 (실험 `실험/채팅-몰림`) ---------------------------------


async def test_자리가_차면_기다리다_거절한다(stream: Stream) -> None:
    """상한을 넘는 턴은 `202` 전에 거절돼야 합니다. 받아 놓고 30초 뒤 풀 대기로 죽이면 안 됩니다."""
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=1, admission_wait=0.05)
    long = _Source([TextDelta("가"), TurnFinished("m", "가")], gap=0.5)
    late = _Source([TurnFinished("m", "나")])
    await runs.admit(long.events(), turn_id=TURN, chat_id=CHAT)

    with pytest.raises(CapacityError):
        await runs.admit(late.events(), turn_id=OTHER, chat_id=OTHER_CHAT)

    assert late.yielded == 0
    assert runs.running == 1
    await _settled(runs)


async def test_기다리는_사이_자리가_비면_받는다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=1, admission_wait=1.0)
    short = _Source([TurnFinished("m", "가")], gap=0.05)
    next_ = _Source([TurnFinished("m", "나")])
    await runs.admit(short.events(), turn_id=TURN, chat_id=CHAT)

    await runs.admit(next_.events(), turn_id=OTHER, chat_id=OTHER_CHAT)
    await _settled(runs)

    assert (short.yielded, next_.yielded) == (1, 1)


async def test_거절에는_다시_시도할_시각이_실린다(stream: Stream) -> None:
    runs = TurnRunService(
        stream, _wire, turn_timeout_seconds=60.0, capacity=1, admission_wait=0.0, retry_after=10
    )
    await runs.admit(
        _Source([TurnFinished("m", "가")], gap=0.3).events(), turn_id=TURN, chat_id=CHAT
    )

    with pytest.raises(CapacityError) as rejected:
        await runs.admit(_Source([]).events(), turn_id=OTHER, chat_id=OTHER_CHAT)

    assert rejected.value.retry_after == 10
    await _settled(runs)


async def test_상한이_없으면_기다리지_않고_받는다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0)
    for i in range(20):
        await runs.admit(
            _Source([TurnFinished("m", "가")], gap=0.05).events(), turn_id=f"T{i}", chat_id=f"C{i}"
        )

    assert runs.running == 20
    await _settled(runs)


async def test_종료_중이면_상한보다_먼저_드레인으로_거절한다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=5, admission_wait=0.5)
    await runs.drain()

    with pytest.raises(DrainingError):
        await runs.admit(_Source([]).events(), turn_id=TURN, chat_id=CHAT)


@pytest.mark.parametrize(
    "events",
    [
        [TurnFinished("m", "가")],
        [ApprovalRequested(ApprovalRequestVo("a1", "call-1", "create_issue"))],
    ],
    ids=["답", "승인 카드"],
)
async def test_조각이_끝나면_자리를_돌려준다(stream: Stream, events: list[TurnEvent]) -> None:
    """승인 카드로 끝난 조각도 끝난 것입니다. 사람을 기다리며 자리를 쥐지 않습니다."""
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=1)
    await runs.admit(_Source(events).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert runs.running == 0


async def test_동시에_몰린_요청은_상한만큼만_받는다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=3, admission_wait=0.0)

    async def one(i: int) -> bool:
        try:
            await runs.admit(
                _Source([TurnFinished("m", "가")], gap=0.1).events(),
                turn_id=f"T{i}",
                chat_id=f"C{i}",
            )
        except CapacityError:
            return False
        return True

    admitted = await asyncio.gather(*(one(i) for i in range(10)))

    assert sum(admitted) == 3
    await _settled(runs)


async def test_자리를_기다리다_끊긴_요청은_자리를_안_쥔다(stream: Stream) -> None:
    """server 가 5초에 끊으면 기다리던 요청이 취소됩니다. 그 요청의 턴이 뒤늦게 돌면 안 됩니다."""
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, capacity=1, admission_wait=5.0)
    await runs.admit(
        _Source([TurnFinished("m", "가")], gap=0.2).events(), turn_id=TURN, chat_id=CHAT
    )
    late = _Source([TurnFinished("m", "나")])
    waiting = asyncio.create_task(runs.admit(late.events(), turn_id=OTHER, chat_id=OTHER_CHAT))
    await asyncio.sleep(0.01)

    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    await _settled(runs)

    assert (late.yielded, stream.names(OTHER)) == (0, [])


# --- 사건마다 드는 왕복 (병목 ④) ------------------------------------------------------------


async def test_사건마다_취소를_따로_묻지_않는다(stream: Stream) -> None:
    """확인은 쓰기와 한 왕복입니다. 사건마다 따로 물으면 조각 200개짜리 턴이 왕복을 400번 합니다."""
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, sweep_seconds=60)
    runs.start(
        _Source([TextDelta("가"), TextDelta("나"), TurnFinished("m", "가나")]).events(),
        turn_id=TURN,
        chat_id=CHAT,
    )
    await _settled(runs)

    assert (stream.cancel_checks, len(stream.entries)) == (0, 3)


# --- 몰림에서 멈춘 턴 (병목 ⑤) ---------------------------------------------------------------


class _Choked(Stream):
    """앞의 `failures` 번은 연결을 못 얻어 던지고 그 뒤로는 씁니다. 풀 대기가 5초를 넘긴 자리입니다."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures

    async def append(self, turn_id: str, event: str, data: str) -> bool:
        if self.failures:
            self.failures -= 1
            raise ConnectionError("No connection available.")
        return await super().append(turn_id, event, data)


async def test_조각_쓰기가_막혀도_error_프레임은_남긴다() -> None:
    """못 쓴 턴을 조용히 접으면 server 워치독이 5분 뒤에야 굳힙니다. 그동안 사용자는 도는 표시만 봅니다."""
    choked = _Choked(failures=1)
    runs = TurnRunService(choked, _wire, turn_timeout_seconds=60.0, terminal_retry=(0.0,))

    runs.start(_Source([TextDelta("가"), TextDelta("나")]).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert choked.names(TURN) == ["error"]


async def test_종료_프레임은_막힘이_풀릴_때까지_몇_번_더_쓴다() -> None:
    choked = _Choked(failures=3)
    runs = TurnRunService(choked, _wire, turn_timeout_seconds=60.0, terminal_retry=(0.0, 0.0, 0.0))

    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert choked.names(TURN) == ["error"]


async def test_끝내_못_쓰면_정해진_횟수만에_접는다() -> None:
    """Valkey 가 정말 죽었으면 쓸 길이 없습니다. 자리를 오래 쥐지 않고 워치독에 넘깁니다."""
    broken = Stream(breaks=True)
    runs = TurnRunService(broken, _wire, turn_timeout_seconds=60.0, terminal_retry=(0.0, 0.0))

    runs.start(_Source([TextDelta("가")]).events(), turn_id=TURN, chat_id=CHAT)
    await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert (runs.running, broken.entries) == (0, [])


# --- 조각 묶기 ------------------------------------------------------------------------------


async def test_창_안에_몰려_온_델타는_이어_붙여_한_프레임으로_쓴다(stream: Stream) -> None:
    """첫 조각은 바로 씁니다. 첫 글자가 늦으면 안 됩니다. 그 뒤로 창 안에 온 것은 모아 씁니다."""
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, delta_interval=60.0)
    source = _Source(
        [TextDelta("가"), TextDelta("나"), TextDelta("다"), TurnFinished("m", "가나다")]
    )

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [
        (TURN, "token", "가"),
        (TURN, "token", "나다"),
        (TURN, "message_end", ""),
    ]


async def test_창이_0_이면_조각마다_쓴다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, delta_interval=0.0)

    runs.start(
        _Source([TextDelta("가"), TextDelta("나"), TextDelta("다")]).events(),
        turn_id=TURN,
        chat_id=CHAT,
    )
    await _settled(runs)

    assert [data for _, _, data in stream.entries] == ["가", "나", "다"]


async def test_창이_지나서_온_조각은_모아_둔_것과_같이_바로_쓴다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, delta_interval=0.1)
    source = _Source([TextDelta("가"), TextDelta("나"), TextDelta("다")], gap=0.06)

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert [data for _, _, data in stream.entries] == ["가", "나다"]


async def test_생각과_답은_섞지_않고_갈래가_바뀌면_앞의_것을_먼저_쓴다(stream: Stream) -> None:
    """생각 문장과 답은 web 이 다른 자리에 그립니다. 답의 첫 조각은 생각 뒤라도 바로 나갑니다."""
    runs = TurnRunService(stream, _thinking_wire, turn_timeout_seconds=60.0, delta_interval=60.0)
    source = _Source(
        [
            ThinkingDelta("계"),
            ThinkingDelta("획"),
            ThinkingDelta("중"),
            TextDelta("답"),
            TextDelta("변"),
            TurnFinished("m", "답변"),
        ]
    )

    runs.start(source.events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert stream.entries == [
        (TURN, "thinking_delta", "계"),
        (TURN, "thinking_delta", "획중"),
        (TURN, "token", "답"),
        (TURN, "token", "변"),
        (TURN, "message_end", ""),
    ]


async def test_소스가_끝나면_모아_둔_조각을_쓴다(stream: Stream) -> None:
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=60.0, delta_interval=60.0)

    runs.start(_Source([TextDelta("가"), TextDelta("나")]).events(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)

    assert [data for _, _, data in stream.entries] == ["가", "나"]


async def test_중지되면_모아_둔_조각을_버린다(stream: Stream) -> None:
    """server 가 `turn_cancelled` 를 쓴 뒤입니다. 그 뒤로 한 프레임도 쓰면 안 됩니다."""
    runs = TurnRunService(
        stream, _wire, turn_timeout_seconds=60.0, delta_interval=60.0, sweep_seconds=0.01
    )
    gate = asyncio.Event()

    async def source() -> AsyncGenerator[TurnEvent, None]:
        yield TextDelta("가")
        yield TextDelta("나")
        await gate.wait()
        yield TextDelta("다")  # pragma: no cover

    async with runs.watching():
        runs.start(source(), turn_id=TURN, chat_id=CHAT)
        while not stream.entries:  # noqa: ASYNC110
            await asyncio.sleep(0)
        stream.cancelled.add(TURN)
        await asyncio.wait_for(_settled(runs), timeout=0.5)

        assert stream.names(TURN) == ["token"]


def _thinking_wire(event: TurnEvent) -> tuple[str, str]:
    if isinstance(event, ThinkingDelta):
        return "thinking_delta", event.text
    return _wire(event)


def _code_wire(event: TurnEvent) -> tuple[str, str]:
    """종료 프레임이 계약 코드로 나가는지 봐야 하는 시험의 변환기입니다."""
    if isinstance(event, TurnFailed):
        return "error", code_of(event.cause)
    return _wire(event)


async def _forever(source: _Source) -> AsyncGenerator[TurnEvent, None]:
    """LLM 을 기다리다 안 오는 소스입니다. 닫히면 `closed` 가 서서 락 해제가 닿았음을 보입니다."""
    try:
        yield TextDelta("가")
        await asyncio.sleep(3600)
    finally:
        source.closed = True


def _capped(stream: Stream, **kwargs: Any) -> TurnRunService:
    return TurnRunService(
        stream,
        _code_wire,
        sweep_seconds=60.0,
        turn_timeout_seconds=3600.0,
        drain_seconds=kwargs.pop("drain_seconds", 0.05),
        drain_settle_seconds=kwargs.pop("drain_settle_seconds", 1.0),
        write_protect_seconds=kwargs.pop("write_protect_seconds", 0.0),
        **kwargs,
    )


async def test_드레인_상한_안에_끝난_턴은_건드리지_않는다(stream: Stream) -> None:
    runs = _capped(stream, drain_seconds=1.0)
    runs.start(
        _Source([TextDelta("가"), TurnFinished("m", "가")], gap=0.01).events(),
        turn_id=TURN,
        chat_id=CHAT,
    )

    await runs.drain()

    assert stream.names(TURN) == ["token", "message_end"]


async def test_드레인_상한을_넘긴_턴은_재시작_코드로_알리고_소스를_닫는다(stream: Stream) -> None:
    """닫혀야 락이 풀립니다. 알림 없이 SIGKILL 이면 server 는 5분 뒤에야 압니다."""
    source = _Source([])
    runs = _capped(stream)
    runs.start(_forever(source), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert stream.entries[-1] == (TURN, "error", "SERVICE_RESTARTING")
    assert source.closed
    assert runs.running == 0


async def test_드레인이_끊은_턴의_종료_프레임은_한_번만_쓴다(stream: Stream) -> None:
    runs = _capped(stream)
    runs.start(_forever(_Source([])), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert stream.names(TURN).count("error") == 1


async def test_종료_프레임을_끝내_못_써도_드레인은_돌아온다(stream: Stream) -> None:
    """Valkey 가 막힌 자리입니다. 알림은 server 워치독이 맡고 이 태스크는 정해진 시간 안에 꺼집니다."""
    stream.breaks = True
    runs = _capped(stream, terminal_retry=(0.01, 0.01))
    runs.start(_forever(_Source([])), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert runs.running == 0


async def test_취소를_삼키는_턴이_있어도_드레인은_정착_기한에_돌아온다(stream: Stream) -> None:
    async def stubborn() -> AsyncGenerator[TurnEvent, None]:
        yield TextDelta("가")
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(3600)  # 드레인의 취소를 삼킵니다
        await asyncio.sleep(3600)  # 뒤의 취소(시험 정리)는 통과합니다

    runs = _capped(stream, drain_settle_seconds=0.1)
    runs.start(stubborn(), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert runs.running == 1
    for task in asyncio.all_tasks():
        if task.get_name() == f"turn:{TURN}":
            task.cancel()
    await _settled(runs)


async def test_취소_뒤_쓰기를_마치는_턴은_보호_시간까지_기다린다(stream: Stream) -> None:
    """승인된 쓰기는 취소를 받아도 끝까지 간 뒤 올립니다. 정착 기한만 기다리면 그 정리가 끊깁니다."""

    async def finishing_write() -> AsyncGenerator[TurnEvent, None]:
        yield TextDelta("가")
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            await asyncio.sleep(0.3)  # 보호받는 쓰기가 끝나는 시간
            raise

    runs = _capped(stream, drain_settle_seconds=0.05, write_protect_seconds=1.0)
    runs.start(finishing_write(), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert runs.running == 0


async def test_보호_시간이_없으면_정착_기한에_돌아온다(stream: Stream) -> None:
    async def finishing_write() -> AsyncGenerator[TurnEvent, None]:
        yield TextDelta("가")
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            await asyncio.sleep(0.3)
            raise

    runs = _capped(stream, drain_settle_seconds=0.05)
    runs.start(finishing_write(), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert runs.running == 1
    await asyncio.sleep(0.5)
    await _settled(runs)


async def test_드레인_중_사용자가_중지하면_재시작_코드를_쓰지_않는다(stream: Stream) -> None:
    """server 가 이미 `turn_cancelled` 를 썼습니다. 스트림 대역은 중지된 턴에 안 씁니다."""
    runs = _capped(stream, drain_seconds=0.2)
    runs.start(_forever(_Source([])), turn_id=TURN, chat_id=CHAT)
    while not stream.entries:  # noqa: ASYNC110
        await asyncio.sleep(0)
    stream.cancelled.add(TURN)

    await asyncio.wait_for(runs.drain(), timeout=5)

    assert stream.names(TURN) == ["token"]


async def test_드레인_상한이_없으면_끝까지_기다린다(stream: Stream) -> None:
    runs = TurnRunService(stream, _code_wire, turn_timeout_seconds=60.0)
    runs.start(
        _Source([TextDelta("가"), TurnFinished("m", "가")], gap=0.05).events(),
        turn_id=TURN,
        chat_id=CHAT,
    )

    await runs.drain()

    assert stream.names(TURN) == ["token", "message_end"]


async def _slow_cleanup(source: _Source, seconds: float) -> AsyncGenerator[TurnEvent, None]:
    """닫을 때 I/O 를 기다리는 소스입니다(락 해제). 그 사이 또 취소가 닿으면 `closed` 가 안 섭니다."""
    try:
        yield TextDelta("가")
        await asyncio.sleep(3600)
    finally:
        # 취소 한 번은 이 정리가 끝까지 가야 합니다. 두 번째 취소는 이 대기를 끊습니다.
        await asyncio.sleep(seconds)
        source.closed = True


async def test_드레인_취소_중에_사용자_중지가_겹쳐도_소스_정리는_끝까지_간다(
    stream: Stream,
) -> None:
    """감시자의 취소가 한 번 더 닿으면 락 해제가 끊겨 다음 턴이 기한까지 기다립니다."""
    source = _Source([])
    runs = TurnRunService(
        stream,
        _code_wire,
        sweep_seconds=0.01,
        turn_timeout_seconds=3600.0,
        drain_seconds=0.05,
        drain_settle_seconds=2.0,
    )
    async with runs.watching():
        runs.start(_slow_cleanup(source, 0.3), turn_id=TURN, chat_id=CHAT)
        drained = asyncio.create_task(runs.drain())
        await asyncio.sleep(0.1)  # 드레인이 취소해 정리 중입니다
        stream.cancelled.add(TURN)  # 이때 사용자가 중지합니다

        await asyncio.wait_for(drained, timeout=5)

        assert source.closed


async def test_사용자_중지로_정리_중인_턴을_드레인이_또_취소하지_않는다(stream: Stream) -> None:
    source = _Source([])
    runs = TurnRunService(
        stream,
        _code_wire,
        sweep_seconds=0.01,
        turn_timeout_seconds=3600.0,
        drain_seconds=0.15,
        drain_settle_seconds=2.0,
    )
    async with runs.watching():
        runs.start(_slow_cleanup(source, 0.5), turn_id=TURN, chat_id=CHAT)
        await asyncio.sleep(0.03)
        stream.cancelled.add(TURN)  # 중지가 먼저 정리를 시작합니다

        await asyncio.wait_for(runs.drain(), timeout=5)

        assert source.closed


async def test_종료_프레임_쓰기가_막혀도_쓰기_태스크가_남지_않는다(
    stream: Stream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """한도 뒤에도 쓰기가 살아 있으면 자원이 닫힌 뒤에 닿습니다."""

    async def hung(turn_id: str, event: str, data: str) -> bool:
        if event == "error":
            await asyncio.sleep(3600)
        return True

    monkeypatch.setattr(stream, "append", hung)
    monkeypatch.setattr(
        "heymoa.application.services.chat.turn_relay.TERMINAL_DEADLINE_SECONDS", 0.05
    )
    before = asyncio.all_tasks()
    runs = _capped(stream)
    runs.start(_forever(_Source([])), turn_id=TURN, chat_id=CHAT)

    await asyncio.wait_for(runs.drain(), timeout=5)
    await asyncio.sleep(0)

    assert asyncio.all_tasks() <= before


class _GatedHeartbeat:
    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.closed: list[tuple[str, str]] = []

    async def open_execution(self, turn_id: str) -> str:
        self.entered.set()
        await self.release.wait()
        return "token"

    async def close_execution(self, turn_id: str, token: str) -> None:
        self.closed.append((turn_id, token))

    @asynccontextmanager
    async def hold_execution(self, turn_id: str, token: str) -> AsyncGenerator[None]:
        yield


async def test_heartbeat_수락_중인_턴도_정원을_차지합니다(stream: Stream) -> None:
    heartbeat = _GatedHeartbeat()
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=1, capacity=1, heartbeat=heartbeat)
    first = asyncio.create_task(runs.admit(_Source([]).events(), turn_id=TURN, chat_id=CHAT))
    try:
        await heartbeat.entered.wait()
        async with asyncio.timeout(0.5):
            with pytest.raises(CapacityError):
                await runs.admit(_Source([]).events(), turn_id=OTHER, chat_id=OTHER_CHAT)
    finally:
        heartbeat.release.set()
        await first
        await runs.drain()


async def test_heartbeat_수락_중_드레인이_시작되면_태스크_없이_생존키를_정리합니다(
    stream: Stream,
) -> None:
    heartbeat = _GatedHeartbeat()
    runs = TurnRunService(stream, _wire, turn_timeout_seconds=1, heartbeat=heartbeat)
    pending = asyncio.create_task(runs.admit(_Source([]).events(), turn_id=TURN, chat_id=CHAT))
    await heartbeat.entered.wait()
    await runs.drain()
    heartbeat.release.set()
    with pytest.raises(DrainingError):
        await pending
    assert (runs.running, heartbeat.closed) == (0, [(TURN, "token")])


# --- 취소 알림과 주기 확인 (PRO-72) ----------------------------------------------------------


async def _stalled(source: _Source) -> AsyncGenerator[TurnEvent, None]:
    """첫 조각 뒤 모델을 기다리다 안 오는 소스입니다. 프레임을 안 쓰니 쓰기 안의 키 확인이 못 봅니다."""
    try:
        yield TextDelta("가")
        await asyncio.Event().wait()
    finally:
        source.closed = True


async def _first_frame(stream: Stream, turn_id: str = TURN) -> None:
    while not stream.names(turn_id):  # noqa: ASYNC110
        await asyncio.sleep(0)


def _noticed(stream: Stream) -> TurnRunService:
    """주기 확인은 사실상 꺼 두고(1시간) 알림만으로 끊기는지 봅니다."""
    return TurnRunService(stream, _wire, sweep_seconds=3600.0, turn_timeout_seconds=60.0)


async def test_알림을_받으면_주기를_기다리지_않고_끊는다(stream: Stream) -> None:
    source = _Source([])
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_stalled(source), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)

        stream.notify(TURN)
        await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert source.closed and stream.cancel_checks == 0


async def test_알림이_사라져도_주기_확인이_키를_보고_끊는다(
    runs: TurnRunService, stream: Stream
) -> None:
    source = _Source([])
    runs.start(_stalled(source), turn_id=TURN, chat_id=CHAT)
    await _first_frame(stream)

    stream.cancelled.add(TURN)  # 키만 있고 알림은 없습니다
    await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert source.closed and stream.cancel_checks >= 1


async def test_알림과_주기_확인이_겹쳐도_한_번만_끊는다(stream: Stream) -> None:
    """두 번째 취소가 닿으면 소스 정리(락 해제)의 대기가 끊깁니다."""
    source = _Source([])
    runs = TurnRunService(stream, _wire, sweep_seconds=0.01, turn_timeout_seconds=60.0)
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_slow_cleanup(source, 0.1), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)

        stream.notify(TURN)
        stream.notify(TURN)
        await asyncio.wait_for(_settled(runs), timeout=2)

    assert source.closed


async def test_다른_프로세스의_턴_알림은_버린다(stream: Stream) -> None:
    source = _Source([])
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_stalled(source), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)

        stream.notify(OTHER)
        await asyncio.sleep(0.05)
        assert runs.running == 1 and not source.closed

        stream.notify(TURN)
        await asyncio.wait_for(_settled(runs), timeout=0.5)


async def test_드레인이_먼저_끊은_턴은_알림이_와도_건드리지_않는다(stream: Stream) -> None:
    source = _Source([])
    runs = TurnRunService(
        stream,
        _code_wire,
        sweep_seconds=3600.0,
        turn_timeout_seconds=3600.0,
        drain_seconds=0.05,
        drain_settle_seconds=2.0,
    )
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_slow_cleanup(source, 0.3), turn_id=TURN, chat_id=CHAT)
        drained = asyncio.create_task(runs.drain())
        await asyncio.sleep(0.1)  # 드레인이 취소해 정리 중입니다
        stream.notify(TURN)

        await asyncio.wait_for(drained, timeout=5)

    assert source.closed


async def test_구독이_끊기면_다시_붙어_알림을_받는다(
    stream: Stream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "heymoa.application.services.chat.turn_run_service._RELISTEN_SECONDS", (0.01, 0.05)
    )
    source = _Source([])
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()
        stream.drop_listener()
        while stream.listens < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.005)
        await stream.listening.wait()

        runs.start(_stalled(source), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)
        stream.notify(TURN)
        await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert source.closed


async def test_watching_을_나가면_감시_태스크가_남지_않는다(stream: Stream) -> None:
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()

    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("turn-cancel:")]


async def test_중지로_정리하는_중에_종료가_또_취소하면_그_취소는_올린다(stream: Stream) -> None:
    """사용자 중지 표식만 보고 삼키면 종료가 낸 취소가 묻혀 태스크가 「끝났다」로 남습니다."""
    source = _Source([])
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_slow_cleanup(source, 0.3), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)
        run = next(task for task in asyncio.all_tasks() if task.get_name() == f"turn:{TURN}")

        stream.notify(TURN)
        while not run.cancelling():  # noqa: ASYNC110
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)  # 중지가 정리를 시작했습니다
        run.cancel()  # 종료가 같은 태스크를 또 취소합니다
        await asyncio.wait({run}, timeout=2)

    assert run.cancelled()


async def test_끝난_턴은_등록부에서_빠지고_같은_턴의_재개도_알림으로_끊긴다(stream: Stream) -> None:
    """승인 뒤 재개는 같은 턴 id 로 새 실행입니다. 앞 실행이 뒤 실행의 자리를 지우면 알림이 안 닿습니다."""
    runs = _noticed(stream)
    async with runs.watching():
        await stream.listening.wait()
        runs.start(_Source([TurnFinished("m", "가")]).events(), turn_id=TURN, chat_id=CHAT)
        await _settled(runs)
        assert not runs._running  # noqa: SLF001

        resumed = _Source([])
        runs.start(_stalled(resumed), turn_id=TURN, chat_id=CHAT)
        await _first_frame(stream)
        stream.notify(TURN)
        await asyncio.wait_for(_settled(runs), timeout=0.5)

    assert resumed.closed and not runs._running  # noqa: SLF001
