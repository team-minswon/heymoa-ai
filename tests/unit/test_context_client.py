"""server 내부 조회 API 클라이언트.

여기서 지키려는 건 셋입니다 — 헤더가 실리는가, 진행 중 회의(요약 없음)를 견디는가,
실패가 도메인 예외로 올라오는가. 마지막이 없으면 httpx 예외가 그래프 밖까지 새서
`error` 이벤트 코드를 정할 수 없습니다.
"""

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.infrastructure.config import ServerSettings
from heymoa_ai.infrastructure.db import psycopg_url
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient

NOTE_CONTEXT: dict[str, Any] = {
    "success": True,
    "data": {
        "noteId": "0HZX2K7M9Q4AF",
        "title": "7월 3주차 스프린트 회의",
        "meetingStatus": "ENDED",
        "transcript": [{"text": "배포 이슈부터 볼게요", "startMs": 0}],
        "analysis": {"overview": "배포 이슈 논의", "actionItems": "- 고치기", "insights": "없음"},
    },
    "error": None,
}

WORKSPACE_NOTES: dict[str, Any] = {
    "success": True,
    "data": {
        "notes": [
            {
                "noteId": "0HZX2K7M9Q4AF",
                "title": "7월 3주차 스프린트 회의",
                "meetingStatus": "ENDED",
                "createdAt": "2026-07-22T00:00:00Z",
                "hasAnalysis": True,
            }
        ]
    },
    "error": None,
}


def _client(handler: object) -> HttpContextClient:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    http = httpx.AsyncClient(transport=transport, base_url="http://server")
    return HttpContextClient(http, token="internal-token")  # noqa: S106 — 테스트용 더미입니다


async def test_노트_컨텍스트에_내부_토큰_헤더가_실린다() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=NOTE_CONTEXT)

    note = await _client(handler).note_context("0HZX2K7M9Q4AF")

    assert seen[0].headers["X-Internal-Token"] == "internal-token"
    assert seen[0].url.path == "/internal/v1/notes/0HZX2K7M9Q4AF/context"
    assert note.title == "7월 3주차 스프린트 회의"
    assert note.transcript[0].text == "배포 이슈부터 볼게요"
    assert note.analysis is not None


async def test_워크스페이스_노트_목록에도_헤더가_실린다() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=WORKSPACE_NOTES)

    notes = await _client(handler).workspace_notes("0WS00000000AA")

    assert seen[0].headers["X-Internal-Token"] == "internal-token"
    assert seen[0].url.path == "/internal/v1/workspaces/0WS00000000AA/notes"
    assert notes[0].hasAnalysis is True


async def test_진행_중_회의는_요약이_없어도_파싱된다() -> None:
    """회의가 안 끝났으면 `analysis`가 `null`로 옵니다. 여기서 터지면 회의 중엔 챗봇이 못 씁니다."""
    body = {**NOTE_CONTEXT, "data": {**NOTE_CONTEXT["data"], "analysis": None}}

    note = await _client(lambda _: httpx.Response(200, json=body)).note_context("N1")

    assert note.analysis is None


@pytest.mark.parametrize("status", [401, 404, 500])
async def test_실패는_도메인_예외로_올라온다(status: int) -> None:
    with pytest.raises(ContextUnavailableError):
        await _client(lambda _: httpx.Response(status, json={})).note_context("N1")


async def test_타임아웃도_도메인_예외로_올라온다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("느립니다", request=request)

    with pytest.raises(ContextUnavailableError):
        await _client(handler).workspace_notes("W1")


def test_checkpointer가_읽을_수_있게_방언을_뗀다() -> None:
    """psycopg는 SQLAlchemy 방언을 못 읽습니다 — `missing "=" after …`로 죽습니다."""
    assert psycopg_url("postgresql+psycopg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
    assert psycopg_url("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_내부_토큰은_찍어도_안_샌다() -> None:
    """`SecretStr`이 아니면 `Settings`를 로그에 한 번 찍는 것으로 끝납니다."""
    settings = ServerSettings(internal_token=SecretStr("super-secret"))

    assert "super-secret" not in repr(settings)
    assert settings.internal_token.get_secret_value() == "super-secret"


async def test_응답_모양이_깨져도_컨텍스트_예외다() -> None:
    """server가 200과 함께 이상한 `data`를 주는 경우입니다.

    검증을 에러 경계 밖에 두면 `ValidationError`가 그대로 새서, 컨텍스트 문제가
    `LLM_PROVIDER_ERROR`로 기록됩니다 — server가 원인을 잘못 읽습니다.
    """
    broken = {"success": True, "data": {"title": "noteId가 없습니다"}, "error": None}

    with pytest.raises(ContextUnavailableError):
        await _client(lambda _: httpx.Response(200, json=broken)).note_context("N1")
