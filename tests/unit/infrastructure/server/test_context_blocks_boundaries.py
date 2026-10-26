"""보조 조회의 실패·화자·다중 회의·취소를 HTTP 경계에서 확인합니다."""

import asyncio
from dataclasses import replace
from typing import Any

import httpx
import pytest

from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.value_objects.note_state import NoteState
from heymoa.infrastructure.agent.chatbot.context.sources import context_blocks
from heymoa.infrastructure.server.context_source import HttpContextSource
from tests.factories.chat import NOTE_ID, context, turn, turn_reads
from tests.factories.policies import PHRASES
from tests.unit.infrastructure.server.test_context_blocks_http import POLICY, _blocks, _page

OTHER = "0OTHERNOTE001"


@pytest.mark.parametrize("status", [403, 503])
async def test_요약_실패도_화자_현황을_없애거나_전사를_대신_읽지_않는다(status: int) -> None:
    block, seen, loaded = await _blocks(review=True, summary_status=status)

    assert (
        "분석 개요: 지금 읽지 못했습니다" in block,
        "이름 없는 화자: 7명" in block,
        loaded,
        [request.url.path.rsplit("/", 1)[-1] for request in seen],
    ) == (True, True, 0, ["notes", "summary", "tidy-status"])


@pytest.mark.parametrize("status", [403, 503])
async def test_첫_전사_페이지_실패는_후반이나_전체_조회로_우회하지_않는다(status: int) -> None:
    block, seen, loaded = await _blocks(review=False, first_status=status)

    assert (block, len([r for r in seen if r.url.path.endswith("/query/transcript")]), loaded) == (
        "",
        1,
        0,
    )


async def test_후반_페이지의_끝_순번이_바뀌면_잘못된_발언을_싣지_않는다() -> None:
    block, seen, _ = await _blocks(review=False, tail_through=12001)

    assert (block, len([r for r in seen if r.url.path.endswith("/query/transcript")])) == ("", 2)


@pytest.mark.parametrize(
    ("speaker", "label", "expected"),
    [
        ({"name": "현재 이름", "label": "S2"}, "S1", "현재 이름"),
        ({"name": None, "label": "S2"}, "S1", "S2"),
        (None, "S1", "S1"),
        ({"name": None, "label": None}, None, "화자 미상"),
    ],
)
async def test_최근_발언의_화자는_이름과_라벨_유무대로_표시한다(
    speaker: dict[str, Any] | None, label: str | None, expected: str
) -> None:
    block, _, _ = await _blocks(
        review=False, speaker_fields={"speaker": speaker, "speakerLabel": label}
    )

    assert f"{expected}: 발언12000" in block


async def _render(source: HttpContextSource, *, review: bool = False) -> str:
    scoped = TurnScopedContext(source, turn_reads())
    status, flow = ("ENDED", "REVIEWABLE") if review else ("IN_PROGRESS", "DIARIZING")
    states = tuple(NoteState(note_id, status, flow) for note_id in (NOTE_ID, OTHER))
    chat_turn = replace(
        turn(note_ids=(NOTE_ID, OTHER), note_states=states),
        requested_by_user_id="user",
        turn_id="turn",
    )
    runtime = replace(context(), turn=chat_turn, sources=scoped)
    try:
        return await context_blocks(POLICY.select_profile(chat_turn), runtime, PHRASES)
    finally:
        await scoped.aclose()


def _workspace(*, status: str = "IN_PROGRESS") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "data": {
                "notes": [
                    {"noteId": note_id, "title": note_id, "meetingStatus": status}
                    for note_id in (NOTE_ID, OTHER)
                ]
            }
        },
    )


async def test_한_회의_HTTP가_실패해도_다음_회의의_최근_발언을_싣는다() -> None:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/notes"):
            return _workspace()
        if request.url.path == f"/internal/v2/notes/{NOTE_ID}/query/transcript":
            return httpx.Response(503)
        if request.url.path == f"/internal/v2/notes/{OTHER}/query/transcript":
            return httpx.Response(200, json={"data": _page([42], 42, False)})
        raise AssertionError(f"요청하지 않은 경로입니다: {request.url.path}")

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        block = await _render(HttpContextSource(client, "token"))

    assert ("발언42" in block, seen[1:]) == (
        True,
        [
            f"/internal/v2/notes/{NOTE_ID}/query/transcript",
            f"/internal/v2/notes/{OTHER}/query/transcript",
        ],
    )


async def test_보조_읽기_중_턴이_취소되면_HTTP와_다음_회의_조회도_멈춘다() -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    release = asyncio.Event()
    seen: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/notes"):
            return _workspace()
        if request.url.path == f"/internal/v2/notes/{NOTE_ID}/query/transcript":
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return httpx.Response(200, json={"data": _page([42], 42, False)})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        pending = asyncio.create_task(_render(HttpContextSource(client, "token")))
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)

    assert (cancelled.is_set(), seen[1:]) == (
        True,
        [f"/internal/v2/notes/{NOTE_ID}/query/transcript"],
    )


async def test_앞_회의의_요약과_화자_현황_실패도_뒤_회의의_검토_현황을_막지_않는다() -> None:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/notes"):
            return _workspace(status="ENDED")
        if f"/notes/{NOTE_ID}/" in request.url.path:
            return httpx.Response(503)
        if request.url.path == f"/internal/v1/notes/{OTHER}/meeting-review/summary":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "status": "SUCCEEDED",
                        "headline": {"text": "뒤 회의의 정본 요약"},
                        "lead": [],
                        "agendas": [],
                    }
                },
            )
        if request.url.path == f"/internal/v1/notes/{OTHER}/tidy-status":
            return httpx.Response(200, json={"data": {"unnamedSpeakerCount": 9}})
        raise AssertionError(f"요청하지 않은 경로입니다: {request.url.path}")

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        block = await _render(HttpContextSource(client, "token"), review=True)

    assert (
        "뒤 회의의 정본 요약" in block,
        "이름 없는 화자: 9명" in block,
        "분석 개요: 지금 읽지 못했습니다" in block,
        "화자 현황: 지금 읽지 못했습니다" in block,
        len(seen),
    ) == (True, True, True, True, 5)
