"""`202` 가 턴보다 먼저 돌아오고, 취소와 종료가 프레임 경계에서 도는가.

응답이 SSE 였을 때는 요청 하나가 턴 하나였습니다. 이제 요청은 접수이고 턴은 태스크입니다.
그 둘 사이의 약속 — 먼저 끊고, 취소 키를 보고, 종료 때 기다린다 — 를 실제 앱과 Valkey 로 봅니다.
"""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
import redis.asyncio as valkey
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from sqlalchemy import create_engine, text

from heymoa.infrastructure.persistence.valkey.turn_lock import lock_key
from heymoa.presentation.dependencies import STATE_KEY
from tests.integration.conftest import (
    cancel_turn,
    chat_app,
    entry_ms,
    new_turn_id,
    turn_frames,
    written_frames,
)

CHAT_ID = "0K9GVJT2C4Q2A"
NOTE_ID = "0NOTE00000001"
WORKSPACE_ID = "0WS0000000001"
MESSAGES = f"/internal/v1/agent-chats/{CHAT_ID}/messages"

Build = Callable[..., BaseChatModel]

OPENING = "회의에서 정한 액션아이템을 정리했습니다." * 5
"""답의 첫 조각입니다. 답 노드가 앞머리(`plan_hold_chars`)를 붙잡으므로, 그보다 길어야 바로 흐릅니다."""

TICK = 0.12
"""시나리오의 시간 단위입니다. 판정이 전부 하한 비교라 이 값이 흔들려도 결과는 안 바뀝니다."""

NOTE_BODY: dict[str, Any] = {
    "success": True,
    "data": {
        "noteId": NOTE_ID,
        "title": "스프린트 회의",
        "meetingStatus": "IN_PROGRESS",
        "transcript": [{"text": "배포 스크립트를 고쳐야 합니다", "startMs": 0}],
        "analysis": None,
    },
    "error": None,
}


def _server(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=NOTE_BODY)


def _app(db: str, valkey_url: str, model: BaseChatModel) -> FastAPI:
    return chat_app(db, model=model, valkey_url=valkey_url, server=httpx.MockTransport(_server))


def _body(turn_id: str, message: str = "정리해 주세요") -> dict[str, Any]:
    return {
        "message": message,
        "workspaceId": WORKSPACE_ID,
        "noteIds": [NOTE_ID],
        "requestedBy": "이민형",
        "turnId": turn_id,
        "toolCredentials": {},
    }


async def _post(app: FastAPI, turn_id: str, message: str = "정리해 주세요") -> httpx.Response:
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        return await client.post(MESSAGES, json=_body(turn_id, message))


async def _names(app: FastAPI, turn_id: str) -> list[str]:
    return [frame["event"] for frame in await turn_frames(app, turn_id)]


async def _first_delta(app: FastAPI, turn_id: str, *, wait_seconds: float = 5.0) -> None:
    """첫 델타가 스트림에 설 때까지 기다립니다.

    턴 준비(체크포인터·서버 왕복)가 `TICK` 보다 길면 sleep 은 첫 토큰 전에 취소 키를 세우고,
    그러면 "그 뒤로 안 쓴다" 가 아니라 "아무것도 안 썼다" 를 보게 됩니다.
    """
    deadline = time.monotonic() + wait_seconds
    while not any(frame.get("delta") for frame in await written_frames(app, turn_id)):
        if time.monotonic() > deadline:
            raise AssertionError("첫 델타가 안 왔습니다")
        await asyncio.sleep(0.02)


async def test_202가_턴이_끝나기_전에_돌아온다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """응답이 첫 프레임을 기다리지 않습니다. 모델이 아직 조용한데 `202` 가 이미 와 있습니다."""
    app = _app(checkpoint_db, valkey_url, timed_model([(TICK * 4, "늦었습니다")]))
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        response = await _post(app, turn_id)
        still_running = getattr(app.state, STATE_KEY).turns.running
        names = await _names(app, turn_id)

    assert (response.status_code, still_running) == (202, 1)
    assert names[0] == "message_start" and names[-1] == "message_end"


async def test_토큰이_뭉치지_않고_스트림에_흘러온다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """모델이 세 청크를 `TICK` 간격으로 흘리면 엔트리 id 의 시각도 그만큼 벌어져야 합니다.

    어딘가에서 모았다가 한꺼번에 쓰면 셋이 같은 밀리초에 찍힙니다. 간격의 **하한**으로
    판정합니다 — 느린 기계는 간격을 늘릴 뿐입니다.
    """
    app = _app(
        checkpoint_db,
        valkey_url,
        timed_model([(0.0, OPENING), (TICK, "아이템은"), (TICK, " 배포 수정")]),
    )
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, turn_id)
        frames = await turn_frames(app, turn_id)

    tokens = [f for f in frames if f["event"] == "token" and f.get("delta")]
    assert len(tokens) >= 2, f"토큰이 하나로 합쳐졌습니다: {[f['event'] for f in frames]}"
    spread_ms = entry_ms(tokens[-1]["id"]) - entry_ms(tokens[0]["id"])
    assert spread_ms >= TICK * 1000, f"토큰이 뭉쳐서 쓰였습니다 (간격 {spread_ms}ms)"


async def test_모델이_터져도_error_프레임으로_닫는다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """종료 프레임 없이 멈추면 server 의 워치독이 5분 뒤에야 실패로 굳힙니다."""
    app = _app(
        checkpoint_db,
        valkey_url,
        timed_model([(0.0, "여기까지")], fail_with="provider가 끊겼습니다"),
    )
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, turn_id)
        frames = await turn_frames(app, turn_id)

    assert frames[-1]["event"] == "error" and frames[-1]["message"]
    assert not any(f["event"] == "message_end" for f in frames)


async def test_취소_키를_보면_그_뒤로_아무것도_안_쓴다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """server 가 이미 `turn_cancelled` 를 썼고 DB 를 굳혔습니다. 우리가 더 쓰면 무시될 뿐이지만,
    `message_end` 가 뒤늦게 서면 되읽는 브라우저가 답이 있다고 믿습니다."""
    app = _app(
        checkpoint_db,
        valkey_url,
        timed_model([(0.0, OPENING), (TICK * 3, "둘째"), (TICK, "셋째")]),
    )
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, turn_id)
        await _first_delta(app, turn_id)
        await cancel_turn(app, turn_id)
        await getattr(app.state, STATE_KEY).turns.drain()
        frames = await written_frames(app, turn_id)

    names = [frame["event"] for frame in frames]
    assert "message_end" not in names, names
    assert "".join(f.get("delta", "") for f in frames) == OPENING


async def test_취소된_턴이_락을_풀어_다음_턴이_돈다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """취소가 소스를 `aclose` 해야 세션과 락이 정리됩니다. 안 되면 다음 턴이 락에서 영영 기다립니다."""
    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, "첫"), (TICK * 3, "둘째")]))
    cancelled, following = new_turn_id(), new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, cancelled)
        await asyncio.sleep(TICK)
        await cancel_turn(app, cancelled)
        await _post(app, following)
        names = await _names(app, following)

    assert names[-1] == "message_end"


async def test_중지된_턴_뒤의_다음_턴은_사용자_말을_잇고_끊긴_답은_안_본다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """중지된 턴의 질문은 이력에 남고, 끝나지 않은 모델 답은 state 에 들지 않습니다."""
    model = timed_model([(0.0, OPENING), (TICK * 3, "둘째")])
    app = _app(checkpoint_db, valkey_url, model)
    cancelled, following = new_turn_id(), new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, cancelled)
        await _first_delta(app, cancelled)
        await cancel_turn(app, cancelled)
        await _until_idle(app)
        await _post(app, following, message="이어서 물어봅니다")
        await _names(app, following)

    last: list[BaseMessage] = model.prompts[-1]  # type: ignore[attr-defined]
    history = [(type(m).__name__, m.content) for m in last if not isinstance(m, SystemMessage)]
    assert history == [("HumanMessage", "정리해 주세요"), ("HumanMessage", "이어서 물어봅니다")]


async def test_모델이_답하는_동안_DB_연결을_쥐지_않는다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """턴 잠금이 연결을 쥐면 동시 턴 수가 풀 크기에 묶이고, 매달린 턴 하나가 연결을 놓지 않습니다."""
    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, OPENING), (TICK * 3, "둘째")]))
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, turn_id)
        await _first_delta(app, turn_id)
        busy = _busy_connections(checkpoint_db)
        await _names(app, turn_id)

    assert busy == 0


def _busy_connections(db: str) -> int:
    """앱 연결 중 쉬고 있지 않은 것입니다. 잠금을 쥔 채 쉬는 연결은 트랜잭션 안에 있어 여기 셉니다."""
    engine = create_engine(db)
    try:
        with engine.connect() as connection:
            return int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity"
                        " WHERE application_name = 'heymoa-ai' AND state <> 'idle'"
                    )
                ).scalar_one()
            )
    finally:
        engine.dispose()


async def _until_idle(app: FastAPI) -> None:
    """도는 턴이 없을 때까지 기다립니다. 드레인은 새 요청을 막아서 쓰지 않습니다."""
    deadline = time.monotonic() + 5
    while getattr(app.state, STATE_KEY).turns.running:  # noqa: ASYNC110 — 끝을 알리는 사건이 없습니다
        if time.monotonic() > deadline:
            raise AssertionError("중지된 턴이 끝나지 않았습니다")
        await asyncio.sleep(0.02)


async def test_종료_중에도_도는_턴은_message_end_까지_쓴다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """SIGTERM 은 취소가 아닙니다. lifespan 이 드레인을 기다린 뒤에야 자원을 닫습니다."""
    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, "가"), (TICK * 2, "나")]))
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        await _post(app, turn_id)

    assert (await written_frames(app, turn_id))[-1]["event"] == "message_end"


async def test_종료_중의_새_요청은_503이다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, "가"), (TICK * 2, "나")]))

    async with app.router.lifespan_context(app):
        await _post(app, new_turn_id())
        draining = asyncio.create_task(getattr(app.state, STATE_KEY).turns.drain())
        await asyncio.sleep(0)
        response = await _post(app, new_turn_id())
        await draining

    assert (response.status_code, response.json()["code"]) == (503, "DRAINING")


async def test_드레인_상한을_넘긴_턴은_재시작_코드로_끝나고_락이_풀린다(
    checkpoint_db: str, valkey_url: str, timed_model: Build
) -> None:
    """SIGTERM 뒤 상한까지 안 끝나는 턴입니다. 종료 프레임이 서고 같은 채팅의 락이 남지 않아야 합니다."""
    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, OPENING), (30.0, "둘째")]))
    turn_id = new_turn_id()

    async with app.router.lifespan_context(app):
        turns = getattr(app.state, STATE_KEY).turns
        turns._drain_seconds = 0.3  # 시험이 상한을 줄입니다
        await _post(app, turn_id)
        await _first_delta(app, turn_id)
        started = time.monotonic()
        await asyncio.wait_for(turns.drain(), timeout=10)
        elapsed = time.monotonic() - started
        frames = await written_frames(app, turn_id)
        client = valkey.Redis.from_url(valkey_url, decode_responses=True)
        try:
            lock_left = await client.exists(lock_key(CHAT_ID))
        finally:
            await client.aclose()

    assert (frames[-1]["event"], frames[-1]["code"]) == ("error", "SERVICE_RESTARTING")
    assert lock_left == 0
    assert elapsed < 5
