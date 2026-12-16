"""채팅 lane 이 `202` 로 끊고 프레임을 턴 스트림에 끝까지 쓰는가, 도구가 heymoa-server 를 실제로 치는가.

응답은 SSE 가 아닙니다(APP-550). 프레임은 Valkey 스트림 `heymoa:turn:{turnId}` 에 서고 server 가
그것을 읽어 흘립니다(APP-541). 그래서 여기서도 스트림을 읽습니다 — `turn_frames`.

**도구 경로는 컨테이너에서만 지나갑니다.** 진짜 모델만 낼 수 있는 출력이라, 가짜가
`function_call` 을 낼 줄 알아야 `tool_call_start`·`tool_call_result` 가 열립니다.
"""

import json
import os
import time
import warnings
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from tests.e2e.pair.latency import measure_turn, record_latency

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"
WORKSPACE = "0K9GVJT2C4W01"

LATENCY_FILE = Path(
    os.environ.get(
        "PAIR_LATENCY_FILE",
        Path(__file__).resolve().parents[3] / ".cache" / "pair" / "chat-latency.jsonl",
    )
)
"""턴마다 지연 한 줄이 쌓이는 곳입니다. 실행을 거듭해 모은 뒤 분위수를 냅니다."""

Call = Callable[..., tuple[int, list[str]]]
Frames = Callable[[str], list[dict[str, Any]]]
Turn = Callable[..., tuple[int, list[dict[str, Any]]]]


def _events(frames: list[dict[str, Any]]) -> list[str]:
    return [frame["event"] for frame in frames]


@pytest.fixture
def turn(ai_call: Call, turn_frames: Frames, request: pytest.FixtureRequest) -> Turn:
    """새 채팅에 턴 하나를 보내고 그 스트림을 종료까지 읽습니다. 지연은 `LATENCY_FILE` 에 남깁니다.

    **범위를 턴마다 받습니다**(APP-482). `noteIds` 가 비면 워크스페이스 범위입니다.
    chat id 와 turn id 는 호출마다 새로 만듭니다. turn id 가 겹치면 지난 실행의 스트림을
    읽어 지금 실행의 실패를 못 보고(`PAIR_KEEP=1` 재실행), chat id 가 겹치면 앞 턴의 도구
    출력이 이력에 남아 가짜 모델이 두 번째 턴으로 보고 도구를 안 부릅니다.
    """

    def send(**extra: object) -> tuple[int, list[dict[str, Any]]]:
        chat_id, turn_id = new_tsid().to_string(), new_tsid().to_string()
        body: dict[str, object] = {
            "message": "이 회의에서 정해진 것을 알려 주세요",
            "workspaceId": WORKSPACE,
            "requestedBy": "민수",
            "turnId": turn_id,
            **extra,
        }
        sent_ms = time.time_ns() // 1_000_000
        status, _ = ai_call(f"/internal/v1/agent-chats/{chat_id}/messages", body)
        frames = turn_frames(turn_id)
        try:
            record_latency(LATENCY_FILE, request.node.name, measure_turn(sent_ms, frames))
        except OSError as error:
            # 측정이라 턴 검사를 깨지 않되, 못 남긴 것은 경고로 보입니다.
            warnings.warn(f"채팅 턴 지연을 남기지 못했습니다: {error}", stacklevel=1)
        return status, frames

    return send


def test_턴은_202로_끊고_message_end로_끝납니다(seeded: None, turn: Turn) -> None:
    """**종료 프레임 없이 멈추면 server 의 워치독이 5분 뒤에야 실패로 굳힙니다.**"""
    status, frames = turn(noteIds=[NOTE])

    assert (status, _events(frames)[-1]) == (202, "message_end")


def test_노트를_집은_턴은_컨텍스트를_서버에서_읽습니다(seeded: None, turn: Turn) -> None:
    _, frames = turn(noteIds=[NOTE])

    assert _events(frames)[0] == "message_start"


def test_노트를_안_집은_턴은_도구를_거쳐_갑니다(seeded: None, turn: Turn) -> None:
    """노트를 안 집으면 워크스페이스 범위라 검색 도구가 붙습니다.

    위임 도구 안에서 탐색 agent 가 부른 조회도 단계 줄로 흐르므로, 시작과 결과가 짝을 이루는지 봅니다.
    """
    _, frames = turn()
    events = _events(frames)

    assert (
        events[:2],
        events.count("tool_call_start") == events.count("tool_call_result") > 0,
    ) == (
        ["message_start", "tool_call_start"],
        True,
    )


@pytest.fixture
def read_tool(fake_model: Callable[..., dict[str, Any]]) -> Iterator[None]:
    """가짜 모델이 목록의 N1 을 읽게 합니다. 스키마로 채운 자리표시 값은 번호표에 없어 도구가 서버까지 안 갑니다."""
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    {"name": "meetings_explore", "args": {"question": "짝 회의 요약", "goal": ""}},
                    {"name": "meeting_summary", "args": {"note": "N1"}},
                    {"name": "report_findings", "args": None},
                ]
            ),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def test_도구_결과가_서버의_실제_노트를_담습니다(
    seeded: None, read_tool: None, turn: Turn, fake_model: Callable[..., dict[str, Any]]
) -> None:
    """**우리 픽스처가 아니라 heymoa-server 가 돌려준 것이어야 합니다.**

    도구 본문은 탐색 agent 의 다음 모델 입력에만 실리므로 가짜 모델이 이 턴에 본 입력 전체에서 찾습니다.
    """
    since = fake_model("/seen")["count"]
    turn()

    assert "짝 회의" in json.dumps(fake_model(f"/seen?since={since}")["inputs"], ensure_ascii=False)


def test_서버가_보내는_노트_상태와_시작_시각을_받아_끝까지_돕니다(seeded: None, turn: Turn) -> None:
    """server(APP-927)가 턴 컨텍스트 설정을 켜면 싣는 모양 그대로입니다(APP-928).

    server 는 `ISO_OFFSET_DATE_TIME` 이라 소수 초가 붙어 옵니다. 요청 스키마가 모르는 필드를 거절하므로
    이름이 하나라도 어긋나면 여기서 202 가 아니라 422 입니다.
    """
    status, frames = turn(
        noteIds=[NOTE],
        noteStates=[
            {"noteId": NOTE, "meetingStatus": "IN_PROGRESS", "analysisFlowStatus": "DIARIZING"}
        ],
        requestedAt="2026-10-08T14:40:12.123456+09:00",
    )

    assert (status, _events(frames)[-1]) == (202, "message_end")


@pytest.fixture
def web_search(fake_model: Callable[..., dict[str, Any]]) -> Iterator[None]:
    """탐색이 못 찾았고 더 찾을 곳이 없다고 보고하면, 오케스트레이터가 웹을 한 번 찾게 합니다(APP-1050)."""
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    {
                        "name": "meetings_explore",
                        "args": {"question": "LangGraph 최신 버전", "goal": "LangGraph 최신 버전"},
                    },
                    {
                        "name": "report_findings",
                        "args": {
                            "findings": [],
                            "headline": "",
                            "searched": "회의 전사",
                            "missing": ["LangGraph 최신 버전"],
                            "exhausted": True,
                        },
                    },
                    {
                        "name": "web_search",
                        "args": {"query": "LangGraph 최신 버전", "reason": "not_in_meetings"},
                    },
                ]
            ),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def test_회의에서_못_찾으면_웹_검색이_단계_카드로_서고_출처가_모델에_닿습니다(
    seeded: None,
    web_search: None,
    server_api: Callable[..., tuple[int, Any]],
    turn_frames: Frames,
    fake_model: Callable[..., dict[str, Any]],
) -> None:
    """server 로 보냅니다. 웹 검색어 검사가 server 에서 멤버·손님 이름을 읽어, server 가 모르는 턴은 막습니다."""
    since = fake_model("/seen")["count"]
    _, created = server_api("POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "짝 점검"})
    chat = created["data"]["chatId"]
    _, sent = server_api(
        "POST",
        f"/v1/agent-chats/{chat}/messages",
        {"message": "LangGraph 최신 버전 알려 주세요", "noteIds": [], "projectIds": []},
    )
    frames = turn_frames(sent["data"]["turnId"])
    results = [
        frame
        for frame in frames
        if frame["event"] == "tool_call_result"
        and "웹 검색" in json.dumps(frame, ensure_ascii=False)
    ]
    seen = json.dumps(fake_model(f"/seen?since={since}")["inputs"], ensure_ascii=False)

    assert (len(results), "pypi.org/project/langgraph" in seen) == (1, True)


def test_영어_요청은_영어_지시문으로_끝까지_돕니다(
    seeded: None,
    turn: Turn,
    fake_model: Callable[..., dict[str, Any]],
) -> None:
    from heymoa.domain.value_objects.language import Language
    from heymoa.infrastructure.policies.loading import load_policies

    since = fake_model("/seen")["count"]
    status, frames = turn(language="en", message="Summarize the meeting.", noteIds=[NOTE])
    seen = json.dumps(fake_model(f"/seen?since={since}")["inputs"], ensure_ascii=False)
    prefix = load_policies(language=Language.EN).prompt_fallbacks["chat/base"][:80]
    assert (status, frames[-1]["event"], json.dumps(prefix, ensure_ascii=False)[1:-1] in seen) == (
        202,
        "message_end",
        True,
    )
