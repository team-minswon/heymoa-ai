"""명제 검색이 전건 피드 대신 순위가 있는 후보 판만 읽는지 확인합니다."""

import asyncio
from dataclasses import replace
from typing import Any

import httpx
import pytest

from heymoa.application.dto.notes import NoteProposalsDto
from heymoa.application.interfaces.search.proposal_search import FoundProposalDto
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.unit.infrastructure.tools.test_proposals_search import NOTE, OTHER, _Index, _search


def _row(identifier: str, content: str = "원본 결정") -> dict[str, Any]:
    return {
        "proposalId": identifier,
        "revision": 2,
        "kind": "DECISION",
        "status": "OPEN",
        "closeReason": None,
        "content": content,
        "createdSequence": 3,
    }


def _page(rows: list[dict[str, Any]], size: int) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "success": True,
            "data": {
                "proposals": rows,
                "batchExhausted": True,
                "nextCandidateIndex": None,
                "examinedThroughCandidateIndex": size,
            },
            "error": None,
        },
    )


class _NoFeed(Sources):
    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        raise AssertionError("검색 결과를 만들려고 변경 피드 전건을 읽었습니다")


async def test_원본_이천개_중_검색_후보_한도만_읽고_기존_판과_순서를_보낸다() -> None:
    source = [_row(f"{identifier:013d}") for identifier in range(1, 2001)]
    ids = [row["proposalId"] for row in source[:30]][::-1]
    seen: list[httpx.Request] = []
    loaded: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == f"/internal/v2/notes/{NOTE}/query/proposal-candidates"
        chosen = request.url.params["candidateIds"].split(",")
        limit = int(request.url.params["limit"])
        by_id = {row["proposalId"]: row for row in source}
        loaded.extend(by_id[identifier] for identifier in chosen[:limit])
        data = _page(loaded, len(chosen)).json()["data"]
        if len(chosen) > limit:
            data.update(
                batchExhausted=False,
                nextCandidateIndex=limit,
                examinedThroughCandidateIndex=limit + 1,
            )
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE))))
    result = await _search(
        _Index(*(FoundProposalDto(NOTE, identifier, 2) for identifier in ids)),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(handle),
        limits=load_policies().chat.limits.rendering,
    )
    assert (result.failed, result.found, len(loaded), len(seen)) == (
        False,
        20,
        20,
        1,
    )
    assert seen[0].url.params["candidateIds"].split(",") == ids
    assert seen[0].url.params["candidateRevisions"].split(",") == ["2"] * len(ids)
    assert (seen[0].url.params["currentOnly"], seen[0].url.params["limit"]) == (
        "true",
        "20",
    )
    assert "전체 검색의 끝이 아닙니다" in result.notice


@pytest.mark.parametrize("status", [200, 503])
async def test_회의를_묶어_순차_읽어도_성공한_후보의_전역_순위와_부분_실패를_보존한다(
    status: int,
) -> None:
    ids = [f"{i:013d}" for i in range(1, 4)]
    rows = {identifier: _row(identifier, f"순위{at}") for at, identifier in enumerate(ids, 1)}
    seen: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        note = request.url.path.split("/")[4]
        seen.append(f"start-{note}")
        await asyncio.sleep(0)
        seen.append(f"end-{note}")
        if note == OTHER and status != 200:
            return httpx.Response(status, json={"success": False, "data": None, "error": None})
        keys = request.url.params["candidateIds"].split(",")
        return _page([rows[key] for key in reversed(keys)], len(keys))

    result = await _search(
        _Index(
            FoundProposalDto(NOTE, ids[0], 2),
            FoundProposalDto(OTHER, ids[1], 2),
            FoundProposalDto(NOTE, ids[2], 2),
        ),
        {"queries": ["결정"]},
        replace(
            context(),
            sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))),
            reads=asyncio.Semaphore(2),
        ),
        transport=httpx.MockTransport(handle),
    )
    assert seen == [f"start-{NOTE}", f"end-{NOTE}", f"start-{OTHER}", f"end-{OTHER}"]
    assert result.failed is False
    if status == 200:
        assert result.found == 3
        assert result.text.index("순위1") < result.text.index("순위2") < result.text.index("순위3")
    else:
        assert result.found == 2
        assert "순위2" not in result.text
        assert "원본 후보는 읽지 못해" in result.notice


@pytest.mark.parametrize("status", [403, 409, 503])
async def test_원본_조회_실패를_피드_우회나_정상_영건으로_바꾸지_않는다(status: int) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"success": False, "data": None, "error": None})

    result = await _search(
        _Index(FoundProposalDto(NOTE, "0000000000001", 2)),
        {"queries": ["결정"]},
        transport=httpx.MockTransport(handle),
    )
    assert (result.failed, result.found, len(seen)) == (True, None, 1)


async def test_첫_회의_후보_조회가_취소되면_다음_회의는_조회하지_않는다() -> None:
    entered, hold, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        entered.set()
        try:
            await hold.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return _page([], 0)

    task = asyncio.create_task(
        _search(
            _Index(
                FoundProposalDto(NOTE, "0000000000001", 2),
                FoundProposalDto(OTHER, "0000000000002", 2),
            ),
            {"queries": ["결정"]},
            transport=httpx.MockTransport(handle),
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (len(seen), cancelled.is_set()) == (1, True)
    finally:
        hold.set()
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
