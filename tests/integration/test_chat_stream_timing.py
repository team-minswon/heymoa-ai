"""SSE가 **언제** 오는지 (APP-203).

기존 `test_chat_stream.py`는 이벤트가 무엇인지만 봅니다. 토큰을 전부 모아 마지막에
한꺼번에 내보내도 그 파일은 초록입니다 — "웹에서 SSE가 한꺼번에 온다"는 제보를
잡아낼 장치가 없었습니다.

여기서는 프레임마다 도착 시각을 남기고 전송 품질을 판정합니다. 내용이 좋은지는
안 봅니다. 그건 `tests/eval`의 몫입니다.

**벽시계 절대값을 단정하지 않습니다.** CI가 느려지면 모든 시각이 같이 밀리므로,
"0.5초 안에"가 아니라 "A가 B보다 먼저"와 "간격이 최소 이만큼"으로 판정합니다.
느린 기계는 간격을 늘릴 뿐 줄이지 않아서, 하한 판정은 흔들리지 않습니다.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel

from conftest import compose_fake
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.api import agent_chats
from heymoa_ai.presentation.app import create_app

CHAT_ID = "0K9GVJT2C4Q2A"
NOTE_ID = "0NOTE00000001"
WORKSPACE_ID = "0WS0000000001"

Build = Callable[..., BaseChatModel]
"""`timed_model` fixture가 주는 팩토리입니다. conftest를 import하면 mypy가 깨집니다."""

TICK = 0.12
"""시나리오의 시간 단위입니다.

짧을수록 테스트가 빠르지만 이벤트 루프 지터에 묻힙니다. 길수록 안정적이지만 스위트가
느려집니다. 판정이 전부 하한 비교라 이 값이 흔들려도 결과는 안 바뀝니다 — 크기가 아니라
**간격이 있느냐**를 보기 때문입니다.
"""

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


@dataclass(frozen=True, slots=True)
class Frame:
    """프레임 하나와 그것이 도착한 시각입니다."""

    at: float
    """스트림을 연 시점 기준 경과 초입니다."""

    name: str
    """named 이벤트면 이벤트명, keepalive comment면 빈 문자열입니다."""

    data: dict[str, Any] = field(default_factory=dict)

    @property
    def is_comment(self) -> bool:
        return not self.name


@dataclass(frozen=True, slots=True)
class Stream:
    """한 턴의 프레임 전부. 지표는 여기서 계산합니다 (정의는 APP-199)."""

    frames: list[Frame]

    @property
    def events(self) -> list[Frame]:
        """keepalive comment를 뺀 named 이벤트입니다."""
        return [f for f in self.frames if not f.is_comment]

    @property
    def names(self) -> list[str]:
        return [f.name for f in self.events]

    def of(self, name: str) -> list[Frame]:
        return [f for f in self.events if f.name == name]

    @property
    def ttft(self) -> float:
        """요청 → **내용이 있는 첫 토큰**.

        `message_start`를 쓰지 않는 이유는 그것이 LLM을 부르기도 전에 나가서 항상
        0에 가깝고 아무것도 안 알려주기 때문입니다.
        """
        tokens = [f for f in self.of("token") if f.data.get("delta")]
        if not tokens:
            raise AssertionError(f"토큰이 하나도 없습니다: {self.names}")
        return tokens[0].at

    @property
    def total(self) -> float:
        return self.events[-1].at

    @property
    def terminal(self) -> str:
        """`message_end` · `error` · `없음` 셋 중 하나입니다.

        계약은 종료 이벤트 없이 닫힌 스트림을 server가 실패로 처리한다고 정합니다.
        그래서 "무종료"는 통과가 아니라 별개의 결과로 갈라 둡니다.
        """
        last = self.names[-1] if self.names else ""
        return last if last in ("message_end", "error") else "없음"


async def _collect(client: httpx.AsyncClient, message: str) -> Stream:
    """프레임마다 도착 시각을 찍어 모읍니다.

    기존 `_send`와 다른 점 둘입니다. 시각을 남기고, keepalive comment를 버리지 않습니다.
    comment는 계약이 요구하는 신호라 검증 대상입니다.
    """
    frames: list[Frame] = []
    started = time.perf_counter()
    async with client.stream(
        "POST",
        f"/internal/v1/agent-chats/{CHAT_ID}/messages",
        json={
            "message": message,
            "scope": "note",
            "chatKind": "personal",
            "workspaceId": WORKSPACE_ID,
            "noteId": NOTE_ID,
            "requestedBy": "이민형",
            "toolCredentials": {},
        },
    ) as response:
        assert response.status_code == 200
        name = ""
        async for line in response.aiter_lines():
            now = time.perf_counter() - started
            if line.startswith(":"):
                frames.append(Frame(at=now, name=""))
            elif line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                frames.append(
                    Frame(at=now, name=name, data=json.loads(line.removeprefix("data: ")))
                )
    return Stream(frames)


def _app(db: str, model: BaseChatModel) -> FastAPI:
    app = create_app(
        Settings(
            database_url=db,
            heymoa_server_base_url="http://server",
            internal_token="internal-token",  # type: ignore[arg-type]  # noqa: S106
            openai_api_key="sk-test",  # type: ignore[arg-type]
        ),
        build=compose_fake(chat_model=model, server=httpx.MockTransport(_server)),
    )
    return app


@asynccontextmanager
async def _serving(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """**진짜 소켓 위에서 재야 합니다.**

    `httpx.ASGITransport`로는 이 파일의 판정이 원리상 불가능합니다. 그 transport는
    `await self.app(...)`를 끝까지 돌려 `body_parts`에 전부 모은 뒤에야 `Response`를
    만들어서, 앱이 아무리 잘 흘려도 클라이언트에는 마지막에 한꺼번에 도착합니다.
    실제로 여기서 모든 프레임이 같은 시각(0.2527s)에 찍혔습니다.

    그래서 uvicorn을 임시 포트에 띄우고 평범한 HTTP로 붙습니다. lifespan도 uvicorn이
    돌리므로 `lifespan_context`를 따로 열지 않습니다.
    """
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if task.done():
                await task  # 기동 실패 예외를 그대로 올립니다
                raise AssertionError("uvicorn이 조용히 끝났습니다")
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            yield client
    finally:
        server.should_exit = True
        await task


async def _run(db: str, model: BaseChatModel, message: str = "정리해 주세요") -> Stream:
    async with _serving(_app(db, model)) as client:
        return await _collect(client, message)


async def test_토큰이_뭉치지_않고_흘러온다(checkpoint_db: str, timed_model: Build) -> None:
    """**이 파일의 본론입니다.**

    모델이 세 청크를 `TICK` 간격으로 흘리면 SSE도 그만큼 벌어져 도착해야 합니다.
    어딘가에서 버퍼링되면 셋이 거의 같은 시각에 몰려 도착하고, 그때 첫 토큰과 마지막
    토큰의 간격이 0에 가까워집니다.

    간격의 **하한**으로 판정합니다. 느린 기계는 간격을 늘릴 뿐이라 흔들리지 않습니다.
    """
    model = timed_model([(0.0, "액션"), (TICK, "아이템은"), (TICK, " 배포 수정")])

    stream = await _run(checkpoint_db, model)

    tokens = [f for f in stream.of("token") if f.data.get("delta")]
    assert len(tokens) >= 2, f"토큰이 하나로 합쳐졌습니다: {stream.names}"
    spread = tokens[-1].at - tokens[0].at
    assert spread >= TICK, (
        f"토큰이 뭉쳐서 도착했습니다 (간격 {spread:.3f}s < {TICK}s). "
        "어딘가에서 스트림을 모았다가 한꺼번에 내보내고 있습니다"
    )


async def test_첫_토큰이_스트림_종료보다_충분히_먼저_온다(
    checkpoint_db: str, timed_model: Build
) -> None:
    """TTFT가 총 소요와 같으면 스트리밍이 아니라 한 번에 내려준 것입니다."""
    model = timed_model([(0.0, "네"), (TICK, " 알겠"), (TICK, "습니다")])

    stream = await _run(checkpoint_db, model)

    assert stream.ttft < stream.total
    assert stream.total - stream.ttft >= TICK, (
        f"첫 토큰({stream.ttft:.3f}s)과 종료({stream.total:.3f}s)가 붙어 있습니다"
    )


async def test_모델이_조용한_구간에_keepalive가_흐른다(
    checkpoint_db: str, monkeypatch: pytest.MonkeyPatch, timed_model: Build
) -> None:
    """승인 대기·긴 추론처럼 이벤트가 없는 구간에서도 연결이 살아 있어야 합니다.

    계약이 정한 간격은 15초 이하인데 그대로 기다리면 테스트가 15초를 씁니다. 검증 대상은
    상수 값이 아니라 **간격이 비면 comment를 흘리는 배선**이라, 간격을 줄여서 봅니다.
    상수가 계약 상한 안에 있는지는 별도로 봅니다(아래 테스트).
    """
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", TICK / 2)
    # 첫 청크 앞의 침묵이 곧 "모델이 생각하는 구간"입니다.
    model = timed_model([(TICK * 4, "늦었습니다")])

    stream = await _run(checkpoint_db, model)

    comments = [f for f in stream.frames if f.is_comment]
    assert comments, "조용한 구간에 keepalive가 하나도 안 나갔습니다. 스트림이 유휴로 끊깁니다"
    assert comments[0].at < stream.ttft, "keepalive가 첫 토큰보다 늦게 나왔습니다"


async def test_이벤트_순서와_완결이_계약대로다(checkpoint_db: str, timed_model: Build) -> None:
    """`message_start` 최초, `message_end` 최후. 그 사이에만 토큰이 옵니다."""
    model = timed_model([(0.0, "가"), (TICK, "나")])

    stream = await _run(checkpoint_db, model)

    assert stream.names[0] == "message_start"
    assert stream.terminal == "message_end"
    assert stream.names.count("message_start") == 1
    assert stream.names.count("message_end") == 1
    start, end = stream.of("message_start")[0], stream.of("message_end")[0]
    assert all(start.at <= f.at <= end.at for f in stream.of("token"))
    assert end.data["messageId"] == start.data["messageId"]


async def test_모델이_터져도_종료_이벤트로_닫는다(checkpoint_db: str, timed_model: Build) -> None:
    """계약이 무종료 스트림을 실패로 정했습니다. 부분 응답도 저장되지 않습니다.

    그래서 모델이 중간에 죽어도 우리는 반드시 `error`로 닫아야 합니다. 여기서
    `terminal`이 `없음`이면 유저가 답을 통째로 잃습니다.
    """
    model = timed_model([(0.0, "여기까지")], fail_with="provider가 끊겼습니다")

    stream = await _run(checkpoint_db, model)

    assert stream.terminal == "error", f"종료 이벤트 없이 끊겼습니다: {stream.names}"
    assert not stream.of("message_end")
    assert stream.of("error")[0].data["message"], "유저에게 보여줄 사유가 비었습니다"


def test_keepalive_상수가_계약_상한_안에_있다() -> None:
    """계약(`asyncapi-server-ai.yml`)이 **15초 이하**로 정했습니다.

    server의 유휴 read timeout이 60초라 이보다 뜸하면 대기 중 스트림이 끊깁니다.
    위 테스트가 간격을 줄여서 배선만 보므로, 실제 값은 여기서 잠급니다.
    """
    assert agent_chats.KEEPALIVE_INTERVAL_SECONDS <= 15.0
