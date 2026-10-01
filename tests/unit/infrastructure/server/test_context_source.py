"""server 내부 조회 API 클라이언트.

지키려는 것이 넷입니다 — 헤더가 실리는가, 진행 중 회의(요약 없음)를 견디는가, 실패가
도메인 예외로 올라오는가, 그리고 그 예외에 전사가 안 실리는가. 셋째가 없으면 httpx
예외가 그래프 밖까지 새서 `error` 이벤트 코드를 정할 수 없습니다.
"""

import asyncio
import logging
from collections.abc import Callable
from copy import deepcopy
from typing import Any

import httpx
import pytest

from heymoa.application.dto.notes import MeetingStatus
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.context_source import HttpContextSource

TOKEN = "internal-token"  # noqa: S105
NOTE_ID = "0HZX2K7M9Q4AF"
WORKSPACE_ID = "0WS00000000AA"
SPOKEN = "배포 이슈부터 볼게요"

NOTE_CONTEXT: dict[str, Any] = {
    "success": True,
    "data": {
        "noteId": NOTE_ID,
        "title": "7월 3주차 스프린트 회의",
        "meetingStatus": "ENDED",
        "transcript": [{"text": SPOKEN, "startMs": 0}],
        "analysis": {"overview": "배포 이슈 논의", "actionItems": "- 고치기", "insights": "없음"},
    },
    "error": None,
}

WORKSPACE_NOTES: dict[str, Any] = {
    "success": True,
    "data": {
        "notes": [
            {
                "noteId": NOTE_ID,
                "title": "7월 3주차 스프린트 회의",
                "meetingStatus": "ENDED",
                "createdAt": "2026-07-22T00:00:00Z",
                "hasAnalysis": True,
            }
        ]
    },
    "error": None,
}

type Handler = Callable[[httpx.Request], httpx.Response]


def _source(handler: Handler, *, retry: bool = False) -> HttpContextSource:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    policy = load_policies().server_reads.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )
    return HttpContextSource(http, TOKEN, policy if retry else None)


def _replying(
    body: dict[str, Any], status: int = 200
) -> tuple[HttpContextSource, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return _source(handler), seen


async def test_노트_조회에_내부_토큰_헤더가_실린다() -> None:
    source, seen = _replying(NOTE_CONTEXT)

    await source.note(NOTE_ID)

    assert seen[0].headers[INTERNAL_TOKEN_HEADER] == TOKEN


async def test_노트_조회_경로가_계약과_같다() -> None:
    source, seen = _replying(NOTE_CONTEXT)

    await source.note(NOTE_ID)

    assert seen[0].url.path == f"/internal/v1/notes/{NOTE_ID}/context"


async def test_봉투를_벗기고_data만_쓴다() -> None:
    """`{success, data, error}`가 계약의 공통 봉투입니다. 벗기지 않으면 필드를 못 찾습니다."""
    source, _ = _replying(NOTE_CONTEXT)

    assert (await source.note(NOTE_ID)).title == "7월 3주차 스프린트 회의"


async def test_전사를_도메인_어휘로_옮긴다() -> None:
    source, _ = _replying(NOTE_CONTEXT)

    assert (await source.note(NOTE_ID)).lines[0].text == SPOKEN


async def test_server가_푼_화자_이름을_옮기고_없으면_비운다() -> None:
    """이름은 server 가 조회 때 풉니다. 필드를 안 싣는 구버전 server 와도 파싱이 됩니다."""
    body = deepcopy(NOTE_CONTEXT)
    body["data"]["transcript"] = [
        {"text": SPOKEN, "startMs": 0, "speaker": "김민수"},
        {"text": SPOKEN, "startMs": 1, "speaker": None},
        {"text": SPOKEN, "startMs": 2},
    ]
    source, _ = _replying(body)

    assert [line.speaker for line in (await source.note(NOTE_ID)).lines] == ["김민수", "", ""]


async def test_진행_중_회의는_요약이_없어도_파싱된다() -> None:
    """회의가 안 끝났으면 `analysis`가 `null`로 옵니다. 여기서 터지면 회의 중엔 챗봇을 못 씁니다."""
    body = {**NOTE_CONTEXT, "data": {**NOTE_CONTEXT["data"], "analysis": None}}
    source, _ = _replying(body)

    assert (await source.note(NOTE_ID)).summary is None


async def test_모르는_회의_상태는_끝난_것으로_본다() -> None:
    """계약에 값이 늘어도 챗봇이 멈추지 않게 합니다."""
    body = {**NOTE_CONTEXT, "data": {**NOTE_CONTEXT["data"], "meetingStatus": "ARCHIVED"}}
    source, _ = _replying(body)

    assert (await source.note(NOTE_ID)).status is MeetingStatus.ENDED


async def test_워크스페이스_목록_경로가_계약과_같다() -> None:
    source, seen = _replying(WORKSPACE_NOTES)

    await source.workspace_notes(WORKSPACE_ID)

    assert seen[0].url.path == f"/internal/v1/workspaces/{WORKSPACE_ID}/notes"


async def test_목록에_워크스페이스_id를_되붙인다() -> None:
    """응답에 없는 값입니다. 없으면 어느 워크스페이스의 목록인지 알 수 없습니다."""
    source, _ = _replying(WORKSPACE_NOTES)

    assert (await source.workspace_notes(WORKSPACE_ID)).workspace_id == WORKSPACE_ID


async def test_요약_유무를_그대로_옮긴다() -> None:
    source, _ = _replying(WORKSPACE_NOTES)

    assert (await source.workspace_notes(WORKSPACE_ID)).notes[0].has_summary


@pytest.mark.parametrize("status", [401, 404, 500])
async def test_실패는_도메인_예외로_올라온다(status: int) -> None:
    source, _ = _replying({}, status=status)

    with pytest.raises(ContextUnavailableError):
        await source.note(NOTE_ID)


async def test_타임아웃도_도메인_예외로_올라온다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("느립니다", request=request)

    with pytest.raises(ContextUnavailableError):
        await _source(handler).workspace_notes(WORKSPACE_ID)


async def test_5xx는_YAML_예산_안에서_다시_읽어_복구합니다() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503)
        return httpx.Response(200, json=WORKSPACE_NOTES)

    result = await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert result.notes and calls == 3


async def test_5xx가_계속되면_YAML_시도_상한에서_멈춥니다() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    retry = load_policies().server_reads
    with pytest.raises(ContextUnavailableError):
        await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert calls == retry.max_attempts


@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ConnectError])
async def test_연결과_시간_초과는_YAML_예산_안에서_다시_읽습니다(
    failure: type[httpx.RequestError],
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise failure("일시 실패", request=request)
        return httpx.Response(200, json=WORKSPACE_NOTES)

    result = await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert result.notes and calls == 3


async def test_4xx는_재시도하지_않습니다() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    with pytest.raises(ContextUnavailableError):
        await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert calls == 1


async def test_깨진_성공_응답은_재시도하지_않습니다() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"success": True, "data": None})

    with pytest.raises(ContextUnavailableError):
        await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert calls == 1


async def test_취소는_재시도나_도메인_오류로_삼키지_않습니다() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _source(handler, retry=True).workspace_notes(WORKSPACE_ID)

    assert calls == 1


async def test_data가_비면_도메인_예외다() -> None:
    """server가 200과 함께 빈 봉투를 줄 수 있습니다."""
    source, _ = _replying({"success": True, "data": None, "error": None})

    with pytest.raises(ContextUnavailableError):
        await source.note(NOTE_ID)


async def test_응답_모양이_깨져도_컨텍스트_예외다() -> None:
    """검증을 에러 경계 밖에 두면 `ValidationError`가 그대로 새서, 컨텍스트 문제가
    `LLM_PROVIDER_ERROR`로 기록됩니다 — server가 원인을 잘못 읽습니다."""
    broken = {"success": True, "data": {"title": "noteId가 없습니다"}, "error": None}
    source, _ = _replying(broken)

    with pytest.raises(ContextUnavailableError):
        await source.note(NOTE_ID)


async def test_예외_문구에_전사가_안_실린다() -> None:
    """**검증 실패 문자열에는 받은 값이 통째로 담깁니다.**

    그대로 올리면 일반 로그에 회의 녹취가 섞입니다. 원인은 `__cause__`로만 남깁니다.
    """
    broken = {"success": True, "data": {"transcript": [{"text": SPOKEN}]}, "error": None}
    source, _ = _replying(broken)

    with pytest.raises(ContextUnavailableError) as caught:
        await source.note(NOTE_ID)

    assert SPOKEN not in str(caught.value)


async def test_응답_모양이_깨지면_걸린_필드를_로그에_남긴다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """채팅은 이 예외를 받아 '못 읽음' 으로 접고 로그를 안 남깁니다. 스키마가 어긋난 자리는 여기서만 보입니다."""
    broken = {"success": True, "data": {"transcript": [{"text": SPOKEN}]}, "error": None}
    source, _ = _replying(broken)

    with caplog.at_level(logging.WARNING), pytest.raises(ContextUnavailableError):
        await source.note(NOTE_ID)

    assert "fields=noteId:missing" in caplog.text


async def test_응답_모양_로그에_전사가_안_실린다(caplog: pytest.LogCaptureFixture) -> None:
    broken = {"success": True, "data": {"transcript": [{"text": SPOKEN}]}, "error": None}
    source, _ = _replying(broken)

    with caplog.at_level(logging.WARNING), pytest.raises(ContextUnavailableError):
        await source.note(NOTE_ID)

    assert SPOKEN not in caplog.text


async def test_한_번_읽기_상한을_넘는_전사_구간은_끝까지_이어_읽는다() -> None:
    """인용 구간이 합쳐져 500줄을 넘으면 앞쪽만 읽고 성공한 것처럼 끝났습니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        after, limit = int(request.url.params["after"]), int(request.url.params["limit"])
        segments = [
            {"sequence": each, "text": f"줄 {each}", "startedAtMs": each * 1000}
            for each in range(after + 1, min(after + limit, 1000) + 1)
        ]
        return httpx.Response(
            200, json={"success": True, "data": {"segments": segments}, "error": None}
        )

    lines = await _source(handler).read_lines(NOTE_ID, first=1, last=800)

    assert (len(lines), lines[-1].text) == (800, "줄 800")
