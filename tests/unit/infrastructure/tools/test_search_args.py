"""검색 일부 성공은 살리되 전부 실패·결함·취소를 빈 결과로 숨기지 않습니다."""

import asyncio

import pytest

from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.tools.search_args import run_queries


async def _fail(error: BaseException) -> list[int]:
    raise error


async def test_모든_질의가_실패하면_정상_0건으로_돌려주지_않는다() -> None:
    with pytest.raises(SearchUnavailableError):
        await run_queries(["출시일"], lambda _query: _fail(SearchUnavailableError("색인 실패")))


@pytest.mark.parametrize("error", [RuntimeError("결함"), asyncio.CancelledError()])
async def test_다른_질의가_성공해도_결함과_취소는_전파한다(error: BaseException) -> None:
    called: list[str] = []

    async def search(query: str) -> list[int]:
        called.append(query)
        if query == "오류":
            raise error
        return []

    with pytest.raises(type(error)):
        await run_queries(["성공", "오류", "미실행"], search)

    assert called == ["성공", "오류"]


async def test_질의가_차례로_끝나고_실패한_질의만_구분해_성공_결과와_함께_남긴다() -> None:
    events: list[str] = []

    async def search(query: str) -> list[int]:
        events.append(f"start-{query}")
        await asyncio.sleep(0)
        events.append(f"end-{query}")
        if query != "마감일":
            raise SearchUnavailableError("색인 실패")
        return [42]

    results, notice = await run_queries(["출시일", "마감일", "공개일"], search)

    assert (
        results,
        events,
        '"order": 1, "query": "출시일"' in notice,
        '"order": 3, "query": "공개일"' in notice,
        '"query": "마감일"' not in notice,
    ) == (
        [[42]],
        ["start-출시일", "end-출시일", "start-마감일", "end-마감일", "start-공개일", "end-공개일"],
        True,
        True,
        True,
    )
