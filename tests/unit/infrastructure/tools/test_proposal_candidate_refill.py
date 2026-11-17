"""정렬 후보 풀에서 현재 원본을 제한 조회하며 탈락한 자리를 보충하는지 확인합니다."""

import asyncio
from dataclasses import replace

import httpx
import pytest

from heymoa.application.interfaces.search.proposal_search import FoundProposalDto
from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.policies.loading import load_policies
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.unit.infrastructure.tools.test_proposal_candidate_reads import _NoFeed, _page, _row
from tests.unit.infrastructure.tools.test_proposals_search import NOTE, OTHER, _Index, _search


class _Origin:
    def __init__(self, eligible: set[tuple[str, str]]) -> None:
        self.eligible = eligible
        self.calls: list[httpx.Request] = []
        self.loaded: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        note = request.url.path.split("/")[4]
        ids = request.url.params["candidateIds"].split(",")
        limit = int(request.url.params["limit"])
        matches = [key for key in ids if (note, key) in self.eligible]
        selected = matches[:limit]
        self.loaded.extend(selected)
        data = _page([_row(key, f"순위{int(key)}") for key in selected], len(ids)).json()["data"]
        if len(matches) > limit:
            data.update(
                batchExhausted=False,
                nextCandidateIndex=ids.index(selected[-1]) + 1,
                examinedThroughCandidateIndex=ids.index(matches[limit]) + 1,
            )
        return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _limits(**values: int) -> RenderingLimits:
    return load_policies().chat.limits.rendering.model_copy(update=values)


async def test_한_회의는_앞_후보가_탈락해도_한_번_조회로_응답_한도만_받는다() -> None:
    ids = [f"{index:013d}" for index in range(1, 61)]
    origin = _Origin({(NOTE, key) for key in ids[20:]})
    result = await _search(
        _Index(*(FoundProposalDto(NOTE, key, 2) for key in ids)),
        {"queries": ["현재 결정"]},
        transport=httpx.MockTransport(origin),
        limits=_limits(),
    )
    assert (
        result.failed,
        result.found,
        len(origin.calls),
        origin.calls[0].url.params["candidateIds"].split(","),
        origin.calls[0].url.params["limit"],
        origin.loaded,
        "일부만 확인했습니다" in result.notice,
        "검사 경계=41, 다음 후보 위치=40" in result.notice,
    ) == (False, 20, 1, ids[:50], "20", ids[20:40], True, True)


@pytest.mark.parametrize(("pool", "expected"), [(50, 0), (100, 20)])
async def test_후보_풀_밖은_보충하지_않고_응답_수와_후보_수를_분리한다(
    pool: int, expected: int
) -> None:
    ids = [f"{index:013d}" for index in range(1, 121)]
    origin = _Origin({(NOTE, key) for key in ids[60:]})
    result = await _search(
        _Index(*(FoundProposalDto(NOTE, key, 2) for key in ids)),
        {"queries": ["현재 결정"]},
        transport=httpx.MockTransport(origin),
        limits=_limits(proposal_candidate_pool=pool),
    )
    assert (
        result.failed,
        result.found,
        len(origin.calls),
        len(origin.calls[0].url.params["candidateIds"].split(",")),
        origin.loaded,
        "전체 검색의 끝이 아닙니다" in result.notice,
    ) == (False, expected, 1, pool, ids[60:80] if expected else [], True)


async def test_회의가_섞이면_탈락한_자리만_채우고_전역_순위를_보존한다() -> None:
    ids = [f"{index:013d}" for index in range(1, 9)]
    ranked = [
        FoundProposalDto(NOTE if at % 2 == 0 else OTHER, key, 2) for at, key in enumerate(ids)
    ]
    origin = _Origin(
        {(item.note_id, item.proposal_id) for item in ranked if item.proposal_id != ids[1]}
    )
    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))))
    result = await _search(
        _Index(*ranked),
        {"queries": ["현재 결정"]},
        ctx,
        transport=httpx.MockTransport(origin),
        limits=_limits(search_hits=3),
    )
    requested = [call.url.params["candidateIds"].split(",") for call in origin.calls]
    assert (
        result.failed,
        result.found,
        requested,
        origin.loaded,
        result.text.index("순위1 · ")
        < result.text.index("순위3 · ")
        < result.text.index("순위4 · "),
    ) == (False, 3, [[ids[0], ids[2]], [ids[1]], [ids[3]]], [ids[0], ids[2], ids[3]], True)


@pytest.mark.parametrize("status", [403, 409, 503])
async def test_실패한_회의는_뒤_후보로_반복하지_않고_다른_회의에서_보충한다(status: int) -> None:
    ids = [f"{index:013d}" for index in range(1, 7)]
    origin = _Origin({(OTHER, key) for key in ids})

    def respond(request: httpx.Request) -> httpx.Response:
        if f"/notes/{NOTE}/" in request.url.path:
            origin.calls.append(request)
            return httpx.Response(status, json={"success": False, "data": None, "error": None})
        return origin(request)

    ranked = [
        FoundProposalDto(NOTE if at % 2 == 0 else OTHER, key, 2) for at, key in enumerate(ids)
    ]
    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))))
    result = await _search(
        _Index(*ranked),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(respond),
        limits=_limits(search_hits=2),
    )
    requested = [call.url.params["candidateIds"].split(",") for call in origin.calls]
    assert (
        result.failed,
        result.found,
        requested,
        origin.loaded,
        "원본 후보는 읽지 못해 확인하지 못했습니다" in result.notice,
        "순위2 · " in result.text and "순위4 · " in result.text,
    ) == (False, 2, [[ids[0]], [ids[1]], [ids[3]]], [ids[1], ids[3]], True, True)


async def test_응답수보다_작은_풀은_확보한_후보만_읽고_종료한다() -> None:
    ids = [f"{index:013d}" for index in range(1, 9)]
    origin = _Origin({(NOTE, key) for key in ids})
    result = await _search(
        _Index(*(FoundProposalDto(NOTE, key, 2) for key in ids)),
        {"queries": ["결정"]},
        transport=httpx.MockTransport(origin),
        limits=_limits(proposal_candidate_pool=3, search_hits=5),
    )
    assert (
        result.found,
        len(origin.calls),
        origin.calls[0].url.params["candidateIds"].split(","),
        origin.calls[0].url.params["limit"],
        origin.loaded,
    ) == (3, 1, ids[:3], "3", ids[:3])


async def test_혼합_회의의_후보가_모두_탈락하면_같은_후보를_다시_읽지_않고_끝낸다() -> None:
    ids = [f"{index:013d}" for index in range(1, 9)]
    origin = _Origin(set())
    ranked = [
        FoundProposalDto(NOTE if at % 2 == 0 else OTHER, key, 2) for at, key in enumerate(ids)
    ]
    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))))
    result = await _search(
        _Index(*ranked),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(origin),
        limits=_limits(proposal_candidate_pool=5, search_hits=2),
    )
    requested = [key for call in origin.calls for key in call.url.params["candidateIds"].split(",")]
    assert (
        result.failed,
        result.found,
        requested,
        "전체 검색의 끝이 아닙니다" in result.notice,
    ) == (False, 0, ids[:5], True)


@pytest.mark.parametrize("cancelled", [True, False], ids=["cancelled", "unexpected-error"])
async def test_보충_중_취소나_예상밖_오류는_즉시_전파하고_뒤_후보를_읽지_않는다(
    cancelled: bool,
) -> None:
    ids = [f"{index:013d}" for index in range(1, 7)]
    origin = _Origin({(OTHER, key) for key in ids})
    seen: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params["candidateIds"])
        if len(seen) == 3:
            raise asyncio.CancelledError if cancelled else RuntimeError("보충 조회 중 오류")
        return origin(request)

    ranked = [
        FoundProposalDto(NOTE if at % 2 == 0 else OTHER, key, 2) for at, key in enumerate(ids)
    ]
    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))))
    with pytest.raises(asyncio.CancelledError if cancelled else RuntimeError):
        await _search(
            _Index(*ranked),
            {"queries": ["결정"]},
            ctx,
            transport=httpx.MockTransport(respond),
            limits=_limits(search_hits=2),
        )
    assert seen == ids[:3]


async def test_원본이_요청한_응답_한도보다_많이_돌려주면_성공으로_싣지_않는다() -> None:
    ids = [f"{index:013d}" for index in range(1, 5)]
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        requested = request.url.params["candidateIds"].split(",")
        return _page([_row(key) for key in requested[:3]], len(requested))

    result = await _search(
        _Index(*(FoundProposalDto(NOTE, key, 2) for key in ids)),
        {"queries": ["결정"]},
        transport=httpx.MockTransport(respond),
        limits=_limits(search_hits=2),
    )
    assert (
        result.failed,
        result.found,
        len(seen),
        "원본 후보는 읽지 못해 확인하지 못했습니다" in result.text,
        "[D" not in result.text,
    ) == (True, None, 1, True, True)
