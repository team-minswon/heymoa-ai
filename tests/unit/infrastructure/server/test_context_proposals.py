"""채팅이 회의의 명제와 전사 구간을 읽는 자리.

명제는 `proposal-changes` 피드를 처음부터 끝까지 읽어 접고, 전사 구간은 `transcript` 를
sequence 로 엽니다. 실패는 다른 근거 조회처럼 `ContextUnavailableError` 로 좁힙니다.
"""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.server.context_source import HttpContextSource

NOTE_ID = "0HZX2K7M9Q4AF"
PROPOSAL = "0K9GVJT2C4Q2A"
FEED = f"/internal/v1/notes/{NOTE_ID}/proposal-changes"
TRANSCRIPT = f"/internal/v1/notes/{NOTE_ID}/transcript"

type Handler = Callable[[httpx.Request], httpx.Response]


def _source(handler: Handler) -> HttpContextSource:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return HttpContextSource(http, "internal-token", None)


def _ok(data: Any) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _revision(number: int, content: str, **fields: Any) -> dict[str, Any]:
    return {
        "proposalId": PROPOSAL,
        "revision": number,
        "kind": "DECISION",
        "status": "OPEN",
        "closeReason": None,
        "content": content,
        "createdSequence": 8,
        "citations": [{"segmentId": "0HZX2K7M9Q4AH", "sequence": 8, "role": "SUPPORTS"}],
        "metadata": {},
        **fields,
    }


def _change(cursor: str, operation: str, *revisions: dict[str, Any]) -> dict[str, Any]:
    return {
        "cursor": cursor,
        "operation": operation,
        "proposalId": PROPOSAL,
        "revisions": list(revisions),
        "addedCitationsRevision": None,
        "addedCitations": [],
        "metadata": {},
    }


def _feed(*pages: list[dict[str, Any]], seen: list[httpx.Request] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        since = request.url.params.get("since")
        index = 0 if since is None else int(since)
        return _ok({"changes": pages[index] if index < len(pages) else []})

    return handler


async def test_명제_피드를_접어_최신_판을_준다() -> None:
    page = [
        _change("1", "CREATE", _revision(1, "3일")),
        _change("2", "AMEND", _revision(2, "17일")),
    ]

    found = await _source(_feed(page)).read_proposals(NOTE_ID)

    assert found.proposals[0].latest.content == "17일"


async def test_인용의_전사_좌표를_판에_싣는다() -> None:
    found = await _source(_feed([_change("1", "CREATE", _revision(1, "3일"))])).read_proposals(
        NOTE_ID
    )

    assert found.proposals[0].latest.cited_sequences == (8,)


async def test_꽉_찬_쪽이면_마지막_커서로_다음_쪽을_읽는다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("heymoa.infrastructure.server.context_source.FEED_PAGE_LIMIT", 1)
    seen: list[httpx.Request] = []
    pages = (
        [_change("1", "CREATE", _revision(1, "3일"))],
        [_change("2", "AMEND", _revision(2, "17일"))],
    )

    found = await _source(_feed(*pages, seen=seen)).read_proposals(NOTE_ID)

    assert ([r.url.params.get("since") for r in seen], found.proposals[0].latest.revision) == (
        [None, "1", "2"],
        2,
    )


async def test_피드가_끝나지_않으면_읽지_못한_것으로_본다(monkeypatch: pytest.MonkeyPatch) -> None:
    """같은 쪽을 계속 주는 서버를 끝까지 따라가면 턴이 안 끝납니다."""
    monkeypatch.setattr("heymoa.infrastructure.server.context_source.FEED_PAGE_LIMIT", 1)

    def endless(request: httpx.Request) -> httpx.Response:
        return _ok({"changes": [_change("1", "CREATE", _revision(1, "3일"))]})

    with pytest.raises(ContextUnavailableError):
        await _source(endless).read_proposals(NOTE_ID)


async def test_실시간_lane이_안_돈_회의는_명제가_없다() -> None:
    assert (await _source(_feed([])).read_proposals(NOTE_ID)).proposals == ()


async def test_피드_경로가_계약과_같다() -> None:
    seen: list[httpx.Request] = []

    await _source(_feed([], seen=seen)).read_proposals(NOTE_ID)

    assert seen[0].url.path == FEED


@pytest.mark.parametrize("status", [401, 404, 500])
async def test_피드_실패는_도메인_예외로_올라온다(status: int) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"success": False, "data": None, "error": None})

    with pytest.raises(ContextUnavailableError):
        await _source(failing).read_proposals(NOTE_ID)


async def test_어긋난_판이_오면_도메인_예외다() -> None:
    """열린 판에 닫힌 이유가 있으면 지금 기준을 정할 수 없습니다."""
    page = [_change("1", "CREATE", _revision(1, "3일", closeReason="RETRACTED"))]

    with pytest.raises(ContextUnavailableError):
        await _source(_feed(page)).read_proposals(NOTE_ID)


def _segments(*sequences: int) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        segments = [
            {
                "segmentId": "0HZX2K7M9Q4AH",
                "sequence": at,
                "text": f"{at}번 발화",
                "startedAtMs": at * 1000,
                "endedAtMs": at * 1000 + 500,
                "finalizedAt": "2026-07-14T01:02:03Z",
                "speakerLabel": "서연" if at % 2 else None,
            }
            for at in sequences
        ]
        return _ok({"segments": segments, "meetingEnded": True, "boundarySequence": 9})

    return handler


async def test_전사_구간은_after와_limit로_연다() -> None:
    seen: list[httpx.Request] = []
    inner = _segments(3, 4, 5)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return inner(request)

    await _source(handler).read_lines(NOTE_ID, first=3, last=5)

    assert (seen[0].url.path, dict(seen[0].url.params)) == (
        TRANSCRIPT,
        {"after": "2", "limit": "3"},
    )


async def test_전사_구간에_좌표와_화자와_시각을_싣는다() -> None:
    lines = await _source(_segments(3)).read_lines(NOTE_ID, first=3, last=3)

    assert (lines[0].sequence, lines[0].speaker, lines[0].start_ms) == (3, "서연", 3000)


async def test_전사_구간_끝을_넘는_줄은_버린다() -> None:
    """좌표에 빈 곳이 있으면 limit 만큼 읽은 줄이 구간 끝을 넘습니다."""
    lines = await _source(_segments(3, 4, 9)).read_lines(NOTE_ID, first=3, last=5)

    assert [line.sequence for line in lines] == [3, 4]
