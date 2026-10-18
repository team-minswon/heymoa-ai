"""검색 일부 성공은 살리되 전부 실패·결함·취소를 빈 결과로 숨기지 않습니다."""

import asyncio

import pytest

from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.tools.search_args import gather_queries


async def _fail(error: BaseException) -> list[int]:
    raise error


async def _empty() -> list[int]:
    return []


async def test_모든_질의가_실패하면_정상_0건으로_돌려주지_않는다() -> None:
    with pytest.raises(SearchUnavailableError):
        await gather_queries([_fail(SearchUnavailableError("색인 실패"))])


@pytest.mark.parametrize("error", [RuntimeError("결함"), asyncio.CancelledError()])
async def test_다른_질의가_성공해도_결함과_취소는_전파한다(error: BaseException) -> None:
    with pytest.raises(type(error)):
        await gather_queries([_empty(), _fail(error)])
