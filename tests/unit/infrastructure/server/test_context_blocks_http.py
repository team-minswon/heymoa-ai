"""보조 블록이 전체 전사를 읽지 않고 정해진 범위만 적재하는 HTTP 경로입니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest

from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.value_objects.note_state import NoteState
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.agent.chatbot.context.sources import context_blocks
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.context_source import HttpContextSource
from tests.factories.chat import NOTE_ID, context, turn, turn_reads
from tests.factories.policies import PHRASES, RENDERING

POLICY = load_policies().chat


def _page(sequences: list[int], through: int, more: bool) -> dict[str, Any]:
    return {
        "segments": [
            {
                "text": f"발언{sequence}",
                "sequence": sequence,
                "startedAtMs": sequence * 1000,
                "speakerLabel": "S1",
                "speaker": {"name": "민수", "label": "S1"},
            }
            for sequence in sequences
        ],
        "throughSequence": through,
        "hasMore": more,
        "nextAfterSequence": sequences[-1] if more and sequences else None,
        "meetingEnded": False,
    }


async def _blocks(
    *,
    review: bool,
    tidy_status: int = 200,
    summary_status: int = 200,
    first_status: int = 200,
    tail_status: int = 200,
    tail_through: int | None = None,
    speaker_fields: dict[str, Any] | None = None,
    through: int = 12000,
    gap: bool = False,
) -> tuple[str, list[httpx.Request], int]:
    seen: list[httpx.Request] = []
    loaded = 0
    assert POLICY.sources is not None
    size = POLICY.sources.recent_transcript.lines

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal loaded
        data: dict[str, Any]
        seen.append(request)
        path = request.url.path
        status = 200
        if path.endswith("/notes"):
            data = {
                "notes": [
                    {
                        "noteId": NOTE_ID,
                        "title": "출시 회의",
                        "meetingStatus": "ENDED" if review else "IN_PROGRESS",
                    }
                ]
            }
        elif path.endswith("/meeting-review/summary"):
            data = {
                "status": "SUCCEEDED",
                "headline": {"text": "저장된 회의 결론"},
                "lead": [],
                "agendas": [],
            }
            status = summary_status
        elif path.endswith("/tidy-status"):
            data, status = {"unnamedSpeakerCount": 7}, tidy_status
        elif path.endswith("/query/transcript"):
            if "afterSequence" not in request.url.params:
                data = _page([1] if through else [], through, bool(through))
                status = first_status
            else:
                sequences = (
                    [through - 2, through] if gap else list(range(through - size + 1, through + 1))
                )
                boundary = through if tail_through is None else tail_through
                data, status = _page(sequences, boundary, False), tail_status
            if speaker_fields is not None:
                for segment in data["segments"]:
                    segment.update(speaker_fields)
            loaded += len(data["segments"]) if status == 200 else 0
        else:
            raise AssertionError(f"보조 블록에서 전체 context를 요청했습니다: {path}")
        return httpx.Response(status, json={"success": status == 200, "data": data, "error": None})

    source = HttpContextSource(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handle)),
        "token",
        None,
    )
    scoped = TurnScopedContext(source, turn_reads())
    state = (
        NoteState(NOTE_ID, "ENDED", "REVIEWABLE")
        if review
        else NoteState(NOTE_ID, "IN_PROGRESS", "DIARIZING")
    )
    chat_turn = replace(
        turn(note_ids=(NOTE_ID,), note_states=(state,)), requested_by_user_id="user", turn_id="turn"
    )
    runtime = replace(context(), turn=chat_turn, sources=scoped)
    await TurnMap(RENDERING, None, PHRASES).build_sections(runtime)
    block = await context_blocks(POLICY.select_profile(chat_turn), runtime, PHRASES)
    await scoped.aclose()
    return block, seen, loaded


async def test_검토_현황은_요약과_메타데이터만_읽고_전사를_적재하지_않는다() -> None:
    block, seen, loaded = await _blocks(review=True)

    assert (
        [request.url.path.rsplit("/", 1)[-1] for request in seen],
        loaded,
        "저장된 회의 결론" in block,
        "이름 없는 화자: 7명" in block,
        dict(seen[-1].url.params),
    ) == (
        ["notes", "summary", "tidy-status"],
        0,
        True,
        True,
        {"requestedBy": "user", "turnId": "turn"},
    )


async def test_최근_발언은_고정_끝_순번의_작은_페이지_두개만_적재한다() -> None:
    block, seen, loaded = await _blocks(review=False)
    requests = [request for request in seen if request.url.path.endswith("/query/transcript")]
    assert POLICY.sources is not None
    size = POLICY.sources.recent_transcript.lines

    assert (
        [dict(request.url.params) for request in requests],
        loaded,
        "민수: 발언12000" in block,
        "발언1\n" in block,
        all(not request.url.path.endswith("/context") for request in seen),
    ) == (
        [
            {"requestedBy": "user", "turnId": "turn", "limit": "1"},
            {
                "requestedBy": "user",
                "turnId": "turn",
                "limit": str(size),
                "throughSequence": "12000",
                "afterSequence": str(12000 - size),
            },
        ],
        size + 1,
        True,
        False,
        True,
    )


async def test_빈_전사는_경계_확인_한번으로_끝낸다() -> None:
    block, seen, loaded = await _blocks(review=False, through=0)

    assert (block, len([r for r in seen if r.url.path.endswith("/query/transcript")]), loaded) == (
        "",
        1,
        0,
    )


async def test_순번_공백은_앞쪽_전사로_채우지_않는다() -> None:
    block, seen, loaded = await _blocks(review=False, gap=True)

    assert (
        "발언11998" in block,
        "발언12000" in block,
        len([r for r in seen if r.url.path.endswith("/query/transcript")]),
        loaded,
    ) == (True, True, 2, 3)


@pytest.mark.parametrize("status", [403, 503])
async def test_화자_현황_실패는_요약을_보존하고_확인_불가로_표시한다(status: int) -> None:
    block, _, loaded = await _blocks(review=True, tidy_status=status)

    assert ("저장된 회의 결론" in block, "화자 현황: 지금 읽지 못했습니다" in block, loaded) == (
        True,
        True,
        0,
    )


@pytest.mark.parametrize("status", [403, 503])
async def test_최근_페이지_실패는_전체_전사_우회나_다음_페이지_추가조회를_하지_않는다(
    status: int,
) -> None:
    block, seen, loaded = await _blocks(review=False, tail_status=status)

    assert (block, len([r for r in seen if r.url.path.endswith("/query/transcript")]), loaded) == (
        "",
        2,
        1,
    )
