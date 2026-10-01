"""한 턴이 얼마나 걸렸나 (APP-199).

"3분 걸린다"는 제보를 숫자로 확인할 방법이 없었습니다. 남는 지연 수치는 분석의
접수→완료 하나뿐이고, **유저가 실제로 느끼는 "화면에 뭔가 처음 뜨기까지"는 아무 데서도
안 쟀습니다.**

여기서는 그 값이 로그로 남는지를 봅니다. 값이 얼마인지가 아니라 **남는지와 무엇을 세는지**가
검증 대상입니다 — 실제 크기는 프로덕션에서 봅니다.
"""

import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolCall

from tests.integration.conftest import (
    ScriptedChatModel,
    _Server,
    chat_app,
    new_turn_id,
    turn_frames,
)

CHAT_ID = "0K9GVJT2C4Q2A"
NOTE_ID = "0NOTE00000001"
WORKSPACE_ID = "0WS0000000001"

Build = Callable[..., BaseChatModel]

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

METRIC_LOGGER = "heymoa.infrastructure.observability.metrics"
"""지표는 전용 로거 하나로 냅니다. 분석과 채팅이 같은 이름으로 나와야 한 번에 grep됩니다."""


def _server(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=NOTE_BODY)


def _app(db: str, valkey_url: str, model: BaseChatModel) -> FastAPI:
    return chat_app(db, model=model, valkey_url=valkey_url, server=httpx.MockTransport(_server))


async def _turn(app: FastAPI, turn_id: str, **extra: Any) -> list[str]:
    """턴 하나를 보내고 종료 프레임까지 기다립니다. 지표는 그 뒤에 남습니다."""
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        response = await client.post(
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": "정리해 주세요",
                "workspaceId": WORKSPACE_ID,
                "noteIds": [NOTE_ID],
                "requestedBy": "이민형",
                "turnId": turn_id,
                "toolCredentials": {},
                **extra,
            },
        )
    assert response.status_code == 202, response.text
    return [frame["event"] for frame in await turn_frames(app, turn_id)]


async def _send(db: str, valkey_url: str, model: BaseChatModel, turn_id: str = "") -> None:
    """한 턴을 끝까지 돌립니다."""
    app = _app(db, valkey_url, model)
    async with app.router.lifespan_context(app):
        await _turn(app, turn_id or new_turn_id())


def _metric_line(caplog: pytest.LogCaptureFixture) -> str:
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == METRIC_LOGGER and "first_token_ms" in r.getMessage()
    ]
    assert lines, (
        f"실행 지표 로그가 없습니다. 남은 로그: {[r.getMessage() for r in caplog.records]}"
    )
    return lines[-1]


async def test_한_턴이_끝나면_ttft와_총소요가_로그에_남는다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """이게 없으면 "3분 걸린다"를 숫자로 확인할 방법이 없습니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send(checkpoint_db, valkey_url, timed_model([(0.0, "네"), (0.05, " 알겠습니다")]))

    line = _metric_line(caplog)
    assert "first_token_ms=" in line
    assert "total_ms=" in line
    assert "run_key=" in line


async def test_턴_id를_주면_그것이_run_key다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """**로그를 server 의 턴 행에 잇는 열쇠입니다.**

    대화로 재면 한 대화의 실행 수십 개가 한 값으로 뭉쳐서 "이 턴이 느렸다"를 못 짚습니다.
    """
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send(checkpoint_db, valkey_url, timed_model([(0.0, "네")]), turn_id="0K9TURN000001")

    assert "run_key=0K9TURN000001" in _metric_line(caplog)


async def test_지표에_이벤트_수와_도구_왕복이_들어간다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """첫 토큰이 늦은 게 추론 때문인지 도구 루프 때문인지 가르려면 왕복 수가 필요합니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send(checkpoint_db, valkey_url, timed_model([(0.0, "가"), (0.05, "나")]))

    line = _metric_line(caplog)
    assert "events=" in line
    assert "tools=" in line


async def test_턴이_실패해도_지표가_남는다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """**실패한 턴이야말로 얼마나 기다렸는지가 궁금합니다.**

    성공 경로에만 지표를 남기면 "느리다"는 제보의 절반을 못 봅니다.
    """
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send(
        checkpoint_db,
        valkey_url,
        timed_model([(0.0, "여기까지")], fail_with="provider가 끊겼습니다"),
    )

    line = _metric_line(caplog)
    assert "outcome=error" in line


async def test_토큰이_하나도_없으면_ttft가_없음으로_남는다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """0으로 남기면 "즉시 응답"으로 읽혀서 분포가 거짓말을 합니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send(checkpoint_db, valkey_url, timed_model([], fail_with="한 글자도 못 냈습니다"))

    line = _metric_line(caplog)
    assert "first_token_ms=없음" in line


async def test_관측이_터져도_스트림은_정상으로_끝난다(
    checkpoint_db: str, valkey_url: str, timed_model: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**부가 기능이 본 기능을 끌고 내려가면 안 됩니다.**

    지표는 `finally`에서 나갑니다. 거기서 예외가 새면 이미 다 만든 답변이 통째로
    사라집니다. 유저는 관측 코드 때문에 답을 잃습니다.
    """
    from heymoa.infrastructure.observability.metrics import report as report_module

    def explode(metrics: object) -> None:
        raise RuntimeError("관측이 터졌습니다")

    monkeypatch.setattr(report_module, "_emit", explode)

    app = _app(checkpoint_db, valkey_url, timed_model([(0.0, "네"), (0.05, " 알겠습니다")]))
    async with app.router.lifespan_context(app):
        events = await _turn(app, new_turn_id())

    assert events[-1] == "message_end", f"관측 예외가 스트림을 깨뜨렸습니다: {events}"


def _calling(name: str) -> ScriptedChatModel:
    """도구를 한 번 부르고 답을 쓰는 대본입니다."""
    return ScriptedChatModel(
        replies=[
            AIMessage(content="", tool_calls=[ToolCall(name=name, args={"note": "N1"}, id="c1")]),
            AIMessage(content="회의는 배포 스크립트 얘기였습니다"),
        ],
        prompts=[],
    )


async def _send_workspace(db: str, valkey_url: str, model: ScriptedChatModel) -> None:
    """범위 없이 보냅니다. 워크스페이스 전체가 범위라 직결 도구가 붙습니다."""
    app = chat_app(
        db,
        model=model,
        valkey_url=valkey_url,
        server=httpx.MockTransport(_Server(note_ids=[NOTE_ID])),
    )
    async with app.router.lifespan_context(app):
        await _turn(app, new_turn_id(), message="무슨 회의였나요?", noteIds=[])


@pytest.mark.usefixtures("direct_tools")
async def test_도구를_돈_턴에는_도구_시간이_남는다(
    checkpoint_db: str, valkey_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """도구가 먹은 시간이 안 갈리면 느린 턴의 원인이 전부 모델로 몰립니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send_workspace(checkpoint_db, valkey_url, _calling("meeting_summary"))

    assert "tool_ms=" in _metric_line(caplog)


async def test_실행까지_못_간_도구_호출은_도구_시간이_아니다(
    checkpoint_db: str, valkey_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """**거절도 시간을 씁니다.** 그것을 도구 시간으로 세면 도구가 느린 것으로 읽힙니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await _send_workspace(checkpoint_db, valkey_url, _calling("없는_도구"))

    assert "tool_ms=" not in _metric_line(caplog)
